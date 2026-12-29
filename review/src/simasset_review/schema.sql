CREATE SCHEMA IF NOT EXISTS review;
SET search_path TO review, public;

CREATE TABLE IF NOT EXISTS assets (
 asset_id uuid PRIMARY KEY, source_namespace text NOT NULL, source_object_id text NOT NULL,
 display_name text NOT NULL, UNIQUE(source_namespace, source_object_id)
);
CREATE TABLE IF NOT EXISTS asset_variants (
 variant_id uuid PRIMARY KEY, asset_id uuid NOT NULL REFERENCES assets,
 content_hash text, physics_json jsonb NOT NULL DEFAULT '{}',
 provenance_json jsonb NOT NULL DEFAULT '{}', UNIQUE(asset_id, content_hash)
);
-- Probe skipped/error outputs may not contain a hash. Keep NULL, never a fake hash.
-- Existing immutable rows and their IDs are preserved by this additive migration.
ALTER TABLE asset_variants ALTER COLUMN content_hash DROP NOT NULL;
CREATE TABLE IF NOT EXISTS test_protocols (
 protocol_id uuid PRIMARY KEY, test_type text NOT NULL, protocol_version text NOT NULL,
 metric_rules jsonb NOT NULL, UNIQUE(test_type, protocol_version)
);
CREATE TABLE IF NOT EXISTS test_cases (
 case_id uuid PRIMARY KEY, variant_id uuid NOT NULL REFERENCES asset_variants,
 protocol_id uuid NOT NULL REFERENCES test_protocols, config_sha256 text NOT NULL,
 config jsonb NOT NULL, UNIQUE(variant_id, protocol_id, config_sha256)
);
CREATE TABLE IF NOT EXISTS test_runs (
 run_id uuid PRIMARY KEY, case_id uuid NOT NULL REFERENCES test_cases,
 source_namespace text NOT NULL, source_run_id text NOT NULL,
 bundle_sha256 text NOT NULL, origin text NOT NULL CHECK(origin IN ('team_shared','local_reproduction','fixture')),
 seed bigint NOT NULL, repeat_index integer,
 simulator text NOT NULL, engine_version text NOT NULL,
 harness_commit text, execution_status text NOT NULL CHECK(execution_status IN ('completed','error','skipped')),
 source_status text NOT NULL, status_reason text, raw_meta jsonb NOT NULL,
 source_manifest jsonb NOT NULL, warnings jsonb NOT NULL,
 imported_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(source_namespace, source_run_id)
);
CREATE TABLE IF NOT EXISTS metric_definitions (
 metric_id uuid PRIMARY KEY, protocol_id uuid NOT NULL REFERENCES test_protocols,
 metric_name text NOT NULL, unit text NOT NULL, calculation_version text NOT NULL,
 UNIQUE(protocol_id, metric_name, calculation_version)
);
CREATE TABLE IF NOT EXISTS run_metrics (
 run_id uuid NOT NULL REFERENCES test_runs, metric_id uuid NOT NULL REFERENCES metric_definitions,
 metric_value double precision, metric_text text, valid boolean NOT NULL,
 invalid_reason text, raw_value text NOT NULL, raw_unit text NOT NULL,
 PRIMARY KEY(run_id, metric_id),
 CHECK(NOT (metric_value IS NOT NULL AND metric_text IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS run_artifacts (
 artifact_id uuid PRIMARY KEY, run_id uuid NOT NULL REFERENCES test_runs,
 artifact_type text NOT NULL, filename text NOT NULL, storage_uri text NOT NULL,
 sha256 text NOT NULL, size_bytes bigint NOT NULL, mime_type text NOT NULL,
 UNIQUE(run_id, filename)
);
CREATE TABLE IF NOT EXISTS run_judgments (
 judgment_id uuid PRIMARY KEY, run_id uuid NOT NULL REFERENCES test_runs,
 outcome text NOT NULL CHECK(outcome IN ('pass','fail','inconclusive')),
 reviewer text NOT NULL, criterion_key text NOT NULL, protocol_version text NOT NULL,
 rationale text NOT NULL, evidence_ids jsonb NOT NULL,
 supersedes_judgment_id uuid UNIQUE REFERENCES run_judgments,
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- Failure/hold reasons chosen with one overall judgment, e.g. ["penetration","stability"].
ALTER TABLE run_judgments ADD COLUMN IF NOT EXISTS reasons jsonb NOT NULL DEFAULT '[]';
-- One judgment per asset file (variant). Rows are only added; the latest row is the asset's
-- judgment and older rows are its history. details: reasons, memo, run_judgment_ids, common_hashes.
CREATE TABLE IF NOT EXISTS asset_judgments (
 judgment_id uuid PRIMARY KEY, variant_id uuid NOT NULL REFERENCES asset_variants,
 outcome text NOT NULL CHECK(outcome IN ('pass','fail','inconclusive')),
 reviewer text NOT NULL, details jsonb NOT NULL,
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
-- The optional picker is enabled only by the local roster command. Never infer
-- ownership of a free-text judgment from a matching display name.
CREATE TABLE IF NOT EXISTS reviewer_settings (
 singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
 enabled boolean NOT NULL DEFAULT false
);
INSERT INTO reviewer_settings DEFAULT VALUES ON CONFLICT DO NOTHING;
CREATE TABLE IF NOT EXISTS reviewers (
 reviewer_id text PRIMARY KEY, name text NOT NULL UNIQUE, active boolean NOT NULL
);
ALTER TABLE run_judgments ADD COLUMN IF NOT EXISTS reviewer_id text REFERENCES reviewers;
ALTER TABLE asset_judgments ADD COLUMN IF NOT EXISTS reviewer_id text REFERENCES reviewers;
CREATE TABLE IF NOT EXISTS reviewer_sessions (
 token_hash text PRIMARY KEY, browser_id text NOT NULL,
 reviewer_id text NOT NULL REFERENCES reviewers,
 started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 last_active_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX IF NOT EXISTS reviewer_sessions_browser ON reviewer_sessions(browser_id);
-- Independent reviews are opt-in. A round's targets and evidence stay fixed.
CREATE TABLE IF NOT EXISTS asset_review_rounds (
 round_id text PRIMARY KEY, source_namespace text NOT NULL, rubric_version text NOT NULL,
 opened_at timestamptz NOT NULL DEFAULT clock_timestamp(), closed_at timestamptz
);
-- Pre-publication rounds that were already closed have no approved snapshot.
ALTER TABLE asset_review_rounds ADD COLUMN IF NOT EXISTS publication_held boolean;
UPDATE asset_review_rounds SET publication_held=(closed_at IS NOT NULL) WHERE publication_held IS NULL;
ALTER TABLE asset_review_rounds ALTER COLUMN publication_held SET DEFAULT false;
ALTER TABLE asset_review_rounds ALTER COLUMN publication_held SET NOT NULL;
CREATE TABLE IF NOT EXISTS asset_review_targets (
 round_id text NOT NULL REFERENCES asset_review_rounds,
 variant_id uuid NOT NULL REFERENCES asset_variants, asset_hash text NOT NULL,
 runs jsonb NOT NULL, PRIMARY KEY(round_id, variant_id)
);
CREATE INDEX IF NOT EXISTS asset_review_targets_variant ON asset_review_targets(variant_id);
CREATE TABLE IF NOT EXISTS asset_review_assignments (
 round_id text NOT NULL, variant_id uuid NOT NULL, reviewer_id text NOT NULL REFERENCES reviewers,
 PRIMARY KEY(round_id, variant_id, reviewer_id),
 FOREIGN KEY(round_id, variant_id) REFERENCES asset_review_targets
);
ALTER TABLE asset_review_targets ADD COLUMN IF NOT EXISTS recorder_id text REFERENCES reviewers;
CREATE TABLE IF NOT EXISTS personal_asset_reviews (
 review_id uuid PRIMARY KEY, round_id text NOT NULL, variant_id uuid NOT NULL, reviewer_id text NOT NULL,
 revision integer NOT NULL CHECK(revision>0),
 outcome text NOT NULL CHECK(outcome IN ('pass','fail','inconclusive')),
 reasons jsonb NOT NULL, memo text NOT NULL, evidence_ids jsonb NOT NULL,
 supersedes_review_id uuid UNIQUE,
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(round_id, variant_id, reviewer_id) REFERENCES asset_review_assignments,
 UNIQUE(round_id, variant_id, reviewer_id, review_id),
 FOREIGN KEY(round_id, variant_id, reviewer_id, supersedes_review_id)
   REFERENCES personal_asset_reviews(round_id, variant_id, reviewer_id, review_id),
 UNIQUE(round_id, variant_id, reviewer_id, revision),
 CHECK((revision=1) = (supersedes_review_id IS NULL))
);
ALTER TABLE personal_asset_reviews ADD COLUMN IF NOT EXISTS evidence_points jsonb NOT NULL DEFAULT '[]';
ALTER TABLE personal_asset_reviews ADD COLUMN IF NOT EXISTS reason_evidence jsonb NOT NULL DEFAULT '[]';
CREATE TABLE IF NOT EXISTS asset_review_publications (
 round_id text NOT NULL, variant_id uuid NOT NULL,
 review_ids uuid[] NOT NULL CHECK(cardinality(review_ids)>=2),
 frozen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(round_id, variant_id),
 FOREIGN KEY(round_id, variant_id) REFERENCES asset_review_targets
);
-- A discussion entry does not become an asset judgment. A final decision links one
-- existing representative row to an approved comparison snapshot.
CREATE TABLE IF NOT EXISTS asset_review_discussions (
 discussion_id uuid PRIMARY KEY, round_id text NOT NULL, variant_id uuid NOT NULL,
 recorder_id text NOT NULL REFERENCES reviewers, recorder_name text NOT NULL,
 note text NOT NULL, recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(round_id, variant_id) REFERENCES asset_review_publications
);
CREATE INDEX IF NOT EXISTS asset_review_discussions_target
 ON asset_review_discussions(round_id, variant_id, recorded_at DESC, discussion_id DESC);
CREATE TABLE IF NOT EXISTS asset_review_decisions (
 round_id text NOT NULL, variant_id uuid NOT NULL,
 judgment_id uuid NOT NULL UNIQUE REFERENCES asset_judgments,
 previous_judgment_id uuid REFERENCES asset_judgments,
 PRIMARY KEY(round_id, variant_id),
 FOREIGN KEY(round_id, variant_id) REFERENCES asset_review_publications
);
ALTER TABLE asset_review_decisions ADD COLUMN IF NOT EXISTS followup_reviewer_id text REFERENCES reviewers;
-- Decision rubric. init-db loads rubric.json; edit the file, not the rows.
CREATE TABLE IF NOT EXISTS review_rubrics (
 rubric_version text NOT NULL, rubric_id text NOT NULL, position integer NOT NULL,
 category text NOT NULL, name text NOT NULL, criterion text NOT NULL,
 threshold text NOT NULL, tests text NOT NULL,
 outcome text NOT NULL CHECK(outcome IN ('pass','fail')),
 PRIMARY KEY(rubric_version, rubric_id)
);
-- Numeric checks and related test types from rubric.json, kept per version so a round keeps its own rules.
ALTER TABLE review_rubrics ADD COLUMN IF NOT EXISTS rules jsonb NOT NULL DEFAULT '{}';
-- Which rubrics a confirmed asset judgment matched. The judgment row itself stays unchanged.
CREATE TABLE IF NOT EXISTS asset_judgment_rubrics (
 judgment_id uuid NOT NULL REFERENCES asset_judgments ON DELETE CASCADE,
 rubric_version text NOT NULL, rubric_id text NOT NULL, position integer NOT NULL,
 PRIMARY KEY(judgment_id, rubric_id),
 FOREIGN KEY(rubric_version, rubric_id) REFERENCES review_rubrics
);
CREATE TABLE IF NOT EXISTS import_attempts (
 attempt_id uuid PRIMARY KEY, source_path text NOT NULL, source_namespace text NOT NULL,
 bundle_sha256 text, run_id uuid REFERENCES test_runs,
 status text NOT NULL CHECK(status IN ('imported','duplicate','conflict','invalid')),
 diagnostics jsonb NOT NULL, created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX IF NOT EXISTS runs_case ON test_runs(case_id);
CREATE INDEX IF NOT EXISTS judgments_run ON run_judgments(run_id, reviewed_at);
CREATE INDEX IF NOT EXISTS asset_judgments_variant ON asset_judgments(variant_id, reviewed_at);
CREATE INDEX IF NOT EXISTS attempts_time ON import_attempts(created_at DESC);

-- Records can be corrected or deleted in the DB. Remove the append-only guard that earlier
-- versions of init-db created.
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['assets','asset_variants','test_protocols','test_cases','test_runs','metric_definitions','run_metrics','run_artifacts','run_judgments','import_attempts'] LOOP
  EXECUTE format('DROP TRIGGER IF EXISTS %I ON review.%I',t||'_immutable',t);
 END LOOP;
END $$;
DROP FUNCTION IF EXISTS review.reject_mutation();

CREATE OR REPLACE VIEW v_run_metrics AS
 SELECT r.run_id, a.display_name AS asset, av.content_hash AS asset_version,
 p.test_type, p.protocol_version, r.seed, r.source_status, r.execution_status, r.origin,
 d.metric_name, m.metric_value, m.metric_text, d.unit, m.valid, m.invalid_reason,
 r.imported_at, c.config->>'condition' AS condition,
 nullif(lower(c.config->>'common_hash'), '') AS common_hash,
 -- Isaac's common_hash omits variant and repeat. Keep the original hash
 -- visible, but use the batch plus stamp when aggregating measurements.
 -- Extra profiles encode kind and joint unit. Their writers have no v4 stamp.
 CASE WHEN starts_with(p.protocol_version, 'isaac-extra-') THEN
   concat_ws(' · ', r.source_namespace, r.origin, r.simulator, r.engine_version, p.protocol_version,
             p.test_type, c.config->>'condition')
 WHEN r.simulator='Isaac Sim' THEN
   concat_ws(' · ', r.raw_meta->>'batch', lower(c.config->>'common_hash'),
             left(r.raw_meta->>'conditions_sha256', 12),
             nullif(r.source_namespace, r.raw_meta->>'batch'))
 ELSE coalesce(nullif(lower(c.config->>'common_hash'), ''), '미기록') END AS comparison_scope
 FROM test_runs r JOIN test_cases c USING(case_id) JOIN asset_variants av USING(variant_id)
 JOIN assets a USING(asset_id) JOIN test_protocols p USING(protocol_id)
 JOIN run_metrics m USING(run_id) JOIN metric_definitions d USING(metric_id);
CREATE OR REPLACE VIEW v_current_judgments AS
 SELECT j.* FROM run_judgments j WHERE NOT EXISTS
 (SELECT 1 FROM run_judgments n WHERE n.supersedes_judgment_id=j.judgment_id)
 AND NOT EXISTS (
  SELECT 1 FROM test_runs r JOIN test_cases c USING(case_id)
  JOIN asset_review_targets t USING(variant_id) WHERE r.run_id=j.run_id);
CREATE OR REPLACE VIEW v_test_coverage AS
 SELECT a.display_name AS asset, p.test_type, r.origin, r.execution_status, r.source_status,
 count(*) AS run_count, count(DISTINCT r.seed) AS distinct_seeds,
 av.content_hash AS asset_version, a.source_namespace, av.variant_id
 FROM test_runs r JOIN test_cases c USING(case_id) JOIN asset_variants av USING(variant_id)
 JOIN assets a USING(asset_id) JOIN test_protocols p USING(protocol_id)
 GROUP BY a.display_name,p.test_type,r.origin,r.execution_status,r.source_status,av.content_hash,a.source_namespace,av.variant_id;
-- Per asset file: run counts by the latest judgment of each run, and the latest asset judgment.
CREATE OR REPLACE VIEW v_asset_judgments AS
 WITH latest_run AS (
  SELECT DISTINCT ON (run_id) run_id, outcome FROM v_current_judgments
  ORDER BY run_id, reviewed_at DESC, judgment_id),
 runs AS (
  SELECT c.variant_id, count(*) AS runs, count(l.run_id) AS reviewed_runs,
  count(*) FILTER (WHERE l.outcome='pass') AS pass_runs,
  count(*) FILTER (WHERE l.outcome='fail') AS fail_runs,
  count(*) FILTER (WHERE l.outcome='inconclusive') AS inconclusive_runs
  FROM test_runs r JOIN test_cases c USING(case_id) LEFT JOIN latest_run l USING(run_id)
  GROUP BY c.variant_id),
 protected AS (SELECT DISTINCT variant_id FROM asset_review_targets),
 latest AS (
  SELECT DISTINCT ON (j.variant_id) j.* FROM asset_judgments j
  WHERE NOT EXISTS (SELECT 1 FROM protected z WHERE z.variant_id=j.variant_id)
     OR (EXISTS (SELECT 1 FROM asset_review_decisions d WHERE d.judgment_id=j.judgment_id)
         AND NOT EXISTS (
          SELECT 1 FROM asset_review_targets t JOIN asset_review_rounds r USING(round_id)
          WHERE t.variant_id=j.variant_id AND r.closed_at IS NULL))
  ORDER BY j.variant_id, j.reviewed_at DESC, j.judgment_id)
 SELECT av.variant_id, a.display_name AS asset, av.content_hash AS asset_version,
 coalesce(runs.runs,0) AS runs,
 CASE WHEN hidden.variant_id IS NULL THEN coalesce(runs.reviewed_runs,0) END AS reviewed_runs,
 CASE WHEN hidden.variant_id IS NULL THEN coalesce(runs.pass_runs,0) END AS pass_runs,
 CASE WHEN hidden.variant_id IS NULL THEN coalesce(runs.fail_runs,0) END AS fail_runs,
 CASE WHEN hidden.variant_id IS NULL THEN coalesce(runs.inconclusive_runs,0) END AS inconclusive_runs,
 latest.judgment_id, latest.outcome, latest.reviewer, latest.details, latest.reviewed_at
 FROM asset_variants av JOIN assets a USING(asset_id)
 LEFT JOIN runs USING(variant_id) LEFT JOIN latest USING(variant_id)
 LEFT JOIN protected hidden USING(variant_id);
-- One row per asset file for dashboard filters. Judgments hidden above stay hidden here.
CREATE OR REPLACE VIEW v_asset_reviews AS
 SELECT j.variant_id, j.asset, j.asset_version,
 CASE WHEN j.asset LIKE 'libero\_%' THEN 'LIBERO' WHEN j.asset LIKE 'palatial\_%' THEN 'Palatial'
  -- Shapes made while building the tests. They are kept, but never put in a round.
  WHEN j.asset ~ '^(blob_mesh|block_|bowl_cad|mug_cad|no_inertial|solid_cyl|sphere|tall_box|white_bowl_cadquery)' THEN 'Test shape'
  ELSE 'Other' END AS source,
 CASE WHEN j.outcome IS NOT NULL THEN 'reviewed'
  WHEN EXISTS (SELECT 1 FROM asset_review_targets t WHERE t.variant_id=j.variant_id) THEN 'in_review'
  ELSE 'unreviewed' END AS review_state,
 j.outcome,
 ARRAY(SELECT m.rubric_id FROM asset_judgment_rubrics m WHERE m.judgment_id=j.judgment_id
  ORDER BY m.position) AS rubrics
 FROM v_asset_judgments j;
CREATE OR REPLACE VIEW v_run_assets AS
 SELECT r.run_id, c.variant_id FROM test_runs r JOIN test_cases c USING(case_id);
CREATE OR REPLACE VIEW v_rubrics AS
 SELECT rubric_version, rubric_id, position, category, name, criterion, threshold, tests, outcome FROM review_rubrics;
-- Servers set up before these views: let the existing Grafana reader see them without a new password.
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='simasset_grafana_reader') THEN
  GRANT SELECT ON review.v_asset_judgments, review.v_asset_reviews, review.v_run_assets, review.v_rubrics TO simasset_grafana_reader;
 END IF;
END $$;
