CREATE SCHEMA IF NOT EXISTS engine_comparison;

CREATE TABLE IF NOT EXISTS engine_comparison.datasets (
    dataset_id text PRIMARY KEY,
    fingerprint text NOT NULL CHECK (fingerprint ~ '^[0-9a-f]{64}$'),
    metadata jsonb NOT NULL CHECK (jsonb_typeof(metadata) = 'object')
);

CREATE TABLE IF NOT EXISTS engine_comparison.runs (
    dataset_id text NOT NULL REFERENCES engine_comparison.datasets,
    group_code text NOT NULL CHECK (group_code IN ('mj', 'native', 'r0', 'f1', 'f1r0')),
    seed integer NOT NULL CHECK (seed BETWEEN 0 AND 9),
    repeat integer NOT NULL CHECK (repeat IN (1, 2)),
    run_key text NOT NULL,
    engine text NOT NULL CHECK (engine IN ('mujoco', 'isaac_sim')),
    engine_version text NOT NULL CHECK (length(engine_version) > 0),
    source_kind text NOT NULL,
    source_run_id text NOT NULL,
    asset_sha256 text NOT NULL CHECK (asset_sha256 ~ '^[0-9a-f]{64}$'),
    metrics jsonb NOT NULL CHECK (jsonb_typeof(metrics) = 'object'),
    context jsonb NOT NULL CHECK (jsonb_typeof(context) = 'object'),
    PRIMARY KEY (dataset_id, group_code, seed, repeat),
    UNIQUE (dataset_id, run_key),
    UNIQUE (dataset_id, source_kind, source_run_id),
    CHECK ((group_code = 'mj') = (engine = 'mujoco')),
    CHECK (group_code <> 'mj' OR repeat = 1),
    CHECK (run_key = group_code || '/seed' || seed || '/repeat' || repeat)
);

CREATE TABLE IF NOT EXISTS engine_comparison.repeat_pairs (
    dataset_id text NOT NULL REFERENCES engine_comparison.datasets,
    group_code text NOT NULL CHECK (group_code <> 'mj'),
    seed integer NOT NULL,
    original_repeat integer GENERATED ALWAYS AS (1) STORED,
    second_repeat integer GENERATED ALWAYS AS (2) STORED,
    context jsonb NOT NULL CHECK (jsonb_typeof(context) = 'object'),
    PRIMARY KEY (dataset_id, group_code, seed),
    FOREIGN KEY (dataset_id, group_code, seed, original_repeat)
        REFERENCES engine_comparison.runs (dataset_id, group_code, seed, repeat),
    FOREIGN KEY (dataset_id, group_code, seed, second_repeat)
        REFERENCES engine_comparison.runs (dataset_id, group_code, seed, repeat)
);

CREATE OR REPLACE FUNCTION engine_comparison.ingest(payload jsonb, content_hash text)
RETURNS text LANGUAGE plpgsql AS $$
DECLARE
    identity text := payload #>> '{dataset,dataset_id}';
    prior text;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended('engine_comparison:' || identity, 0));
    SELECT fingerprint INTO prior
      FROM engine_comparison.datasets WHERE dataset_id = identity;
    IF FOUND THEN
        IF prior <> content_hash THEN
            RAISE EXCEPTION 'conflicting content for dataset %', identity;
        END IF;
        RETURN 'duplicate';
    END IF;

    INSERT INTO engine_comparison.datasets VALUES (identity, content_hash, payload->'dataset');
    INSERT INTO engine_comparison.runs
        (dataset_id, group_code, seed, repeat, run_key, engine, engine_version,
         source_kind, source_run_id, asset_sha256, metrics, context)
    SELECT identity, r->>'group', (r->>'seed')::int, (r->>'repeat')::int, r->>'run_key',
           r->>'engine', r->>'engine_version', r->>'source_kind', r->>'source_run_id',
           r->>'asset_sha256', r->'metrics',
           r - ARRAY['group','seed','repeat','run_key','engine','engine_version','source_kind',
                     'source_run_id','asset_sha256','metrics']
      FROM jsonb_array_elements(payload->'runs') AS values(r);

    INSERT INTO engine_comparison.repeat_pairs (dataset_id, group_code, seed, context)
    SELECT identity, p->>'group', (p->>'seed')::int,
           p - ARRAY['group','seed','original_run_key','second_run_key']
      FROM jsonb_array_elements(payload->'repeat_pairs') AS values(p);

    RETURN 'imported';
END;
$$;

CREATE OR REPLACE VIEW engine_comparison.run_export AS
 SELECT dataset_id, group_code, seed, repeat,
        context || metrics || jsonb_build_object(
           'group', group_code, 'seed', seed, 'repeat', repeat, 'run_key', run_key,
           'engine', engine, 'engine_version', engine_version, 'source_kind', source_kind,
           'source_run_id', source_run_id, 'asset_sha256', asset_sha256) AS data
   FROM engine_comparison.runs;

CREATE OR REPLACE VIEW engine_comparison.repeat_pair_export AS
 SELECT p.dataset_id, p.group_code, p.seed,
        p.context || jsonb_build_object(
           'group', p.group_code, 'seed', p.seed,
           'original_run_key', a.run_key, 'second_run_key', b.run_key) AS data
   FROM engine_comparison.repeat_pairs p
   JOIN engine_comparison.runs a ON (a.dataset_id, a.group_code, a.seed, a.repeat) =
       (p.dataset_id, p.group_code, p.seed, p.original_repeat)
   JOIN engine_comparison.runs b ON (b.dataset_id, b.group_code, b.seed, b.repeat) =
       (p.dataset_id, p.group_code, p.seed, p.second_repeat);

-- The two archives use distinct physics models and different contact detectors.
-- Pair by dataset, seed, pass and intended comparison only. Null propagates.
CREATE OR REPLACE VIEW engine_comparison.descriptive_deltas AS
 SELECT a.dataset_id, a.seed, a.repeat, a.run_key AS reference_run_key,
        b.run_key AS target_run_key,
        CASE WHEN a.group_code = 'mj' THEN 'native_engine' ELSE 'isaac_material' END AS comparison_scope,
        (b.metrics->>'tilt_2s_deg')::double precision - (a.metrics->>'tilt_2s_deg')::double precision AS tilt_delta_deg,
        (b.metrics->>'peak_to_2s_mm')::double precision - (a.metrics->>'peak_to_2s_mm')::double precision AS peak_delta_mm,
        (b.metrics->>'xy_2s_mm')::double precision - (a.metrics->>'xy_2s_mm')::double precision AS xy_delta_mm
   FROM engine_comparison.runs a
   JOIN engine_comparison.runs b USING (dataset_id, seed, repeat)
  WHERE (a.group_code = 'mj' AND b.group_code = 'native')
     OR (a.group_code = 'native' AND b.group_code IN ('r0', 'f1', 'f1r0')
         AND a.engine_version = b.engine_version AND a.asset_sha256 = b.asset_sha256);

CREATE OR REPLACE FUNCTION engine_comparison.export(identity text)
RETURNS jsonb LANGUAGE sql STABLE AS $$
    SELECT jsonb_build_object(
        'format_version', 1,
        'dataset', d.metadata,
        'runs', COALESCE((SELECT jsonb_agg(x.data ORDER BY x.repeat, x.group_code, x.seed)
             FROM engine_comparison.run_export x WHERE x.dataset_id = d.dataset_id), '[]'),
        'repeat_pairs', COALESCE((SELECT jsonb_agg(x.data ORDER BY x.group_code, x.seed)
             FROM engine_comparison.repeat_pair_export x WHERE x.dataset_id = d.dataset_id), '[]'))
    FROM engine_comparison.datasets d WHERE d.dataset_id = identity;
$$;
