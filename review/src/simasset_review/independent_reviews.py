"""Round administration and private append-only asset assessments."""
from collections import Counter
from contextlib import nullcontext
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .artifacts import ArtifactIntegrityError, recheck_verified_artifacts, verify_frozen_artifacts
from .bundle import uid
from .reviewers import InvalidSession, enabled
from .run_context import extra_context
from .rubrics import OTHER_REASON, round_rubrics

ROUND_ID_PATTERN = r'^[a-z0-9][a-z0-9_-]{0,63}$'
TIMESERIES_CHANNELS = {'timeseries.csv': 'asset', 'timeseries_probe.csv': 'probe', 'timeseries_pick.csv': 'pick'}
OUTCOMES = ('pass', 'fail', 'inconclusive')
# Reasons from before the rubric; saved drafts and older rounds may still hold them.
LEGACY_REASONS = {'penetration', 'stability', 'motion', 'cavity', 'pick'}
MAX_EVIDENCE_SECONDS = 86400


class ReviewUnavailable(Exception):
    """The requested assignment is unavailable to this reviewer."""


class MixedCommonProtocol(ArtifactIntegrityError):
    """The runs pinned to one asset disagree about the common protocol."""


class Target(BaseModel):
    model_config = ConfigDict(extra='forbid')

    variant_id: UUID
    asset_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    run_ids: list[UUID] = Field(min_length=1)
    reviewers: list[str] = Field(min_length=1)
    recorder_id: str | None = None

    @model_validator(mode='after')
    def check_duplicates(self):
        if len(set(self.run_ids)) != len(self.run_ids) or len(set(self.reviewers)) != len(self.reviewers):
            raise ValueError('실행 또는 평가자 배정이 중복됐습니다.')
        if self.recorder_id is not None and self.recorder_id not in self.reviewers:
            raise ValueError('기록 담당은 해당 파일의 배정자 중에서 지정해주세요.')
        return self


class RoundManifest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    schema_version: Literal[1]
    round_id: str = Field(pattern=ROUND_ID_PATTERN)
    # One batch name, or a list when a round pins runs from several batches.
    source_namespace: str | list[str]
    rubric_version: str = Field(min_length=1, max_length=100)
    targets: list[Target] = Field(min_length=1)

    @field_validator('source_namespace')
    @classmethod
    def batches(cls, value):
        names = [value] if isinstance(value, str) else value
        names = [name.strip() for name in names]
        if not names or any(not 1 <= len(name) <= 128 for name in names):
            raise ValueError('실행 묶음을 하나 이상, 각각 128자 이하로 지정해주세요.')
        if len(set(names)) != len(names):
            raise ValueError('같은 실행 묶음을 두 번 지정할 수 없습니다.')
        if not all(name.isprintable() for name in names):
            raise ValueError('실행 묶음과 평가 기준에 제어 문자를 쓸 수 없습니다.')
        return names[0] if len(names) == 1 else names

    @field_validator('rubric_version')
    @classmethod
    def printable(cls, value):
        if not value.isprintable():
            raise ValueError('실행 묶음과 평가 기준에 제어 문자를 쓸 수 없습니다.')
        return value

    @property
    def namespaces(self):
        return [self.source_namespace] if isinstance(self.source_namespace, str) else self.source_namespace

    @property
    def namespace_label(self):
        # Stored in the existing text column for display; checks use each run's own batch.
        return ', '.join(self.namespaces)

    @field_validator('targets')
    @classmethod
    def unique_variants(cls, targets):
        if len({target.variant_id for target in targets}) != len(targets):
            raise ValueError('같은 에셋 파일을 두 번 배정할 수 없습니다.')
        return targets


def read_round(path: Path):
    return RoundManifest.model_validate_json(path.read_bytes())


def has_round_schema(conn):
    return conn.execute("SELECT to_regclass('review.asset_review_rounds') IS NOT NULL AS ready").fetchone()['ready']


def has_publication_schema(conn):
    return conn.execute("SELECT to_regclass('review.asset_review_publications') IS NOT NULL AS ready").fetchone()['ready']


def has_decision_schema(conn):
    return conn.execute("SELECT to_regclass('review.asset_review_decisions') IS NOT NULL AS ready").fetchone()['ready']


def lock_asset(conn, variant_id):
    # The legacy endpoint and the round opener share this lock. Once a round
    # opens, a legacy save can no longer change the representative assessment.
    key = uid('asset-judgment-lock', variant_id)
    conn.execute('SELECT pg_advisory_xact_lock(%s)', (int.from_bytes(key.bytes[:8], 'big', signed=True),))


def active_round(conn, variant_id, *, lock=False):
    query = '''SELECT r.round_id, r.source_namespace, r.rubric_version, r.closed_at, t.asset_hash, t.runs
        FROM asset_review_targets t JOIN asset_review_rounds r USING(round_id)
        WHERE t.variant_id=%s AND r.closed_at IS NULL'''
    if lock:
        query += ' FOR SHARE OF r'
    return conn.execute(query, (variant_id,)).fetchone()


def protected_variant_ids(conn, variant_ids=None):
    """Any assigned file stays masked, including after the round closes."""
    if not has_round_schema(conn) or (variant_ids is not None and not variant_ids):
        return set()
    query = """SELECT DISTINCT variant_id FROM (
        SELECT variant_id FROM asset_review_targets
        UNION ALL
        SELECT (run->>'source_variant_id')::uuid FROM asset_review_targets t
        CROSS JOIN LATERAL jsonb_array_elements(t.runs) run
        WHERE run ? 'source_variant_id'
    ) protected"""
    if variant_ids is None:
        rows = conn.execute(query)
    else:
        rows = conn.execute(query + ' WHERE variant_id=ANY(%s)', (list(variant_ids),))
    return {row['variant_id'] for row in rows}


def guard_legacy_judgments(conn, variant_id):
    if protected_variant_ids(conn, [variant_id]):
        raise ValueError('독립 평가 대상입니다. 기존 판정은 저장할 수 없습니다.')


def frozen_runs(conn, variant_id, namespaces, run_ids):
    """The exact imported results and artifact hashes that constitute the assignment."""
    if isinstance(variant_id, str):
        variant_id = UUID(variant_id)
    return frozen_batch(conn, [variant_id], namespaces, run_ids)[variant_id]


def frozen_batch(conn, variants, namespaces, run_ids, *, file_index=None):
    # Resolve metadata for a bounded queue page together, retaining each file's identity.
    # Binary UUID arrays need a consistent type even for string IDs from manifests.
    run_ids = [v if isinstance(v, UUID) else UUID(v) for v in run_ids]
    grouped = {key: [] for key in variants}
    runs = conn.execute('''SELECT c.variant_id, r.run_id::text, r.source_run_id, r.source_namespace,
           r.seed, r.bundle_sha256, r.source_status, r.execution_status, r.harness_commit,
           p.test_type, p.protocol_version, c.config_sha256, c.config->>'condition' AS condition,
           c.config->>'common_version' AS common_version,
           nullif(lower(c.config->>'common_hash'), '') AS common_hash,
           CASE WHEN r.simulator='Isaac Sim' THEN r.raw_meta->>'batch' END AS isaac_batch,
           r.raw_meta->>'video_status' AS video_status, c.config->>'kind' AS extra_kind
        FROM test_runs r JOIN test_cases c USING(case_id) JOIN test_protocols p USING(protocol_id)
        WHERE c.variant_id=ANY(%s) AND r.source_namespace=ANY(%s) AND r.run_id=ANY(%b)
        ORDER BY p.test_type, condition, r.seed, r.run_id''',
        (list(variants), list(namespaces), run_ids)).fetchall()
    # A queue page already reads every file's metadata. Keep storage paths
    # outside the frozen payload and avoid a separate lookup per asset.
    location = ', storage_uri' if file_index is not None else ''
    artifacts = conn.execute(f'''SELECT run_id::text, artifact_id::text, filename, artifact_type, sha256{location}
        FROM run_artifacts WHERE run_id=ANY(%b) ORDER BY run_id, filename''', (run_ids,)).fetchall()
    bundles = {run['run_id']: run['bundle_sha256'] for run in runs}
    by_run = {run['run_id']: [] for run in runs}
    for artifact in artifacts:
        if artifact['run_id'] in by_run:
            if file_index is not None:
                uri = artifact.pop('storage_uri')
                file_index[artifact['artifact_id']] = {**artifact, 'storage_uri': uri,
                                                      'bundle_sha256': bundles[artifact['run_id']]}
            by_run[artifact['run_id']].append(artifact)
    for run in runs:
        # Do not alter snapshots already frozen for legacy rounds.
        if not run['isaac_batch']:
            del run['isaac_batch']
        kind, video = run.pop('extra_kind', None), run.pop('video_status', None)
        if run['protocol_version'].startswith('isaac-extra-'):
            run.update(extra_context(kind, video))
        run['artifacts'] = by_run[run['run_id']]
        grouped[run.pop('variant_id')].append(run)
    return grouped


def queue_metadata(conn, targets):
    variants = {v for t in targets for v in source_variants(t['variant_id'], t['runs'])}
    ids = {UUID(run['run_id']) for t in targets for run in t['runs']}
    batches = {ns for t in targets for ns in frozen_namespaces(t)}
    versions = {r['variant_id']: r['content_hash'] for r in conn.execute(
        'SELECT variant_id,content_hash FROM asset_variants WHERE variant_id=ANY(%s)', (list(variants),))}
    files = {}
    grouped = frozen_batch(conn, variants, batches, list(ids), file_index=files)
    return versions, grouped, files


def frozen_namespaces(target):
    return {run.get('source_namespace') for run in target['runs']} - {None} or {target['source_namespace']}


def source_variants(variant_id, runs):
    return {variant_id} | {UUID(run['source_variant_id']) for run in runs if 'source_variant_id' in run}


def selected_runs(grouped, variants, ids):
    selected = []
    for variant in variants:
        for run in grouped[variant]:
            if run['run_id'] in ids:
                selected.append({**run, 'source_variant_id': str(variant)} if len(variants) > 1 else run)
    return sorted(selected, key=lambda r: (r['test_type'], r['condition'] is None,
                                           r['condition'] or '', r['seed'], r['run_id']))


def check_common_protocol(runs):
    # Equal missing fields preserve legacy batches. Compare recorded fields
    # and their presence across every run pinned to the same file.
    stamps = {((run.get('common_version') or '').strip(), (run.get('common_hash') or '').strip().lower(),
               run.get('isaac_batch'), run.get('extra_kind'))
              for run in runs}
    if (len(stamps) > 1 or any('source_variant_id' in r for r in runs)) and not compatible_batches(runs):
        raise MixedCommonProtocol('공통규약 기록이 섞여 있습니다. 같은 규약의 근거로 새 회차를 배정해주세요.')


def compatible_batches(runs):
    """Only distinct conditions from stamped, native Isaac runs may span dates."""
    if not runs or any(not r.get('source_variant_id') or not r.get('isaac_batch')
                       or r.get('extra_kind') or not r.get('common_version') or not r.get('common_hash')
                       for r in runs):
        return False
    stamps = {(r['common_version'], r['common_hash'], r['isaac_batch'].rsplit('-', 1)[0]) for r in runs}
    conditions = {(r.get('test_type', r.get('test')), r['condition'], r['seed']) for r in runs}
    variants = {r['source_variant_id'] for r in runs}
    return len(stamps) == 1 and len(conditions) == len(runs) and len(variants) > 1


def resolve_variants(conn, namespaces, target):
    """Resolve the exact selection, including the source file of each run."""
    rows = conn.execute("""SELECT DISTINCT c.variant_id, a.source_object_id, a.display_name,
            v.content_hash, r.simulator, r.raw_meta->>'batch' AS batch, r.source_namespace,
            r.engine_version, r.repeat_index, r.raw_meta->>'variant' AS variant,
            r.raw_meta->>'engine_image' AS image, r.raw_meta->>'physics_dt' AS dt,
            r.origin, p.protocol_version
        FROM test_runs r JOIN test_cases c USING(case_id) JOIN asset_variants v USING(variant_id)
        JOIN assets a USING(asset_id) JOIN test_protocols p USING(protocol_id)
        WHERE r.source_namespace=ANY(%s) AND r.run_id=ANY(%b)""",
        (namespaces, target.run_ids)).fetchall()
    variants = {r['variant_id'] for r in rows}
    if target.variant_id not in variants:
        raise ValueError('실행이 지정한 에셋 파일 또는 실행 묶음에 속하지 않습니다.')
    if any(r['content_hash'] != target.asset_hash for r in rows):
        raise ValueError('에셋 파일 ID 또는 해시를 확인해주세요.')
    if len(variants) > 1:
        identity = {(r['source_object_id'], r['display_name'], r['engine_version'], r['repeat_index'],
                     r['variant'], r['image'], r['dt'], r['origin']) for r in rows}
        if len(identity) != 1 or any(r['simulator'] != 'Isaac Sim' or r['batch'] != r['source_namespace']
                or not r['batch'] or r['variant'] != 'native' or r['repeat_index'] != 1
                or not r['image'] or not r['dt'] or r['protocol_version'].startswith('isaac-extra-') for r in rows):
            raise ValueError('같은 원본과 실행 설정의 Isaac Sim 결과만 한 대상으로 묶을 수 있습니다.')
    return variants


def apply_round(settings, manifest, *, check_only=False):
    with settings.connect() as conn:
        if check_only:
            conn.autocommit = True
        if not has_decision_schema(conn):
            raise ValueError('먼저 simasset-review init-db를 실행해주세요.')
        if not enabled(conn):
            raise ValueError('먼저 평가자 선택 명단을 적용해주세요.')
        sources = {}
        used = set()
        for target in manifest.targets:
            variants = resolve_variants(conn, manifest.namespaces, target)
            if variants & used:
                raise ValueError('같은 에셋 파일이 여러 대상에 배정되었습니다.')
            used.update(variants)
            sources[target.variant_id] = variants
        if not check_only:
            for variant in sorted(used):
                lock_asset(conn, variant)
        if conn.execute('SELECT 1 FROM asset_review_rounds WHERE round_id=%s', (manifest.round_id,)).fetchone():
            raise ValueError('이미 사용한 회차 ID입니다. 새 회차 ID를 지정해주세요.')
        if not check_only:
            created = conn.execute("""INSERT INTO asset_review_rounds(round_id,source_namespace,rubric_version)
                VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING round_id""",
                (manifest.round_id, manifest.namespace_label, manifest.rubric_version)).fetchone()
            if not created:
                raise ValueError('이미 사용한 회차 ID입니다. 새 회차 ID를 지정해주세요.')
        for target in manifest.targets:
            runs = validate_round_target(conn, settings, manifest.namespaces, target,
                                         sources[target.variant_id], check_only=check_only)
            if check_only:
                continue
            conn.execute("""INSERT INTO asset_review_targets(round_id,variant_id,asset_hash,runs,recorder_id)
                VALUES (%s,%s,%s,%s,%s)""",
                (manifest.round_id, target.variant_id, target.asset_hash, Jsonb(runs), target.recorder_id))
            for reviewer_id in target.reviewers:
                conn.execute('INSERT INTO asset_review_assignments VALUES (%s,%s,%s)',
                             (manifest.round_id, target.variant_id, reviewer_id))


def validate_round_target(conn, settings, namespaces, target, variants, *, check_only):
    if conn.execute("""SELECT 1 FROM asset_review_targets t JOIN asset_review_rounds r USING(round_id)
        WHERE r.closed_at IS NULL AND (t.variant_id=ANY(%s) OR EXISTS (
          SELECT 1 FROM jsonb_array_elements(t.runs) run
          WHERE (run->>'source_variant_id')::uuid=ANY(%s)))""", (list(variants), list(variants))).fetchone():
        raise ValueError(f'이미 진행 중인 에셋 파일입니다 ({target.variant_id}).')
    grouped = frozen_batch(conn, variants, namespaces, target.run_ids)
    runs = selected_runs(grouped, variants, {str(v) for v in target.run_ids})
    if len(runs) != len(target.run_ids):
        raise ValueError(f'실행이 지정한 에셋 파일 또는 실행 묶음에 속하지 않습니다 ({target.variant_id}).')
    try:
        check_common_protocol(runs)
        if check_only:
            verify_frozen_artifacts(conn, settings.state/'objects', runs)
    except ArtifactIntegrityError as error:
        raise ValueError(f'{target.variant_id}: {error}') from error
    roster = conn.execute('SELECT reviewer_id FROM reviewers WHERE active AND reviewer_id=ANY(%s)',
                          (target.reviewers,)).fetchall()
    if len(roster) != len(target.reviewers):
        raise ValueError(f'활성 명단에 없는 평가자가 배정됐습니다 ({target.variant_id}).')
    return runs


def round_candidates(settings, namespaces):
    """List imported files and run IDs to copy into an operator-reviewed manifest."""
    namespaces = [namespaces] if isinstance(namespaces, str) else list(namespaces)
    with settings.connect() as conn:
        rows = conn.execute("""SELECT v.variant_id::text, v.content_hash AS asset_hash, a.display_name AS asset,
               a.source_object_id, min(r.source_namespace) AS namespace,
               bool_and(r.simulator='Isaac Sim' AND r.raw_meta->>'batch'=r.source_namespace
                   AND r.raw_meta->>'physics_dt' IS NOT NULL AND r.raw_meta->>'engine_image' IS NOT NULL
                   AND r.raw_meta->>'variant'='native' AND r.repeat_index=1
                   AND NOT starts_with(p.protocol_version,'isaac-extra-')) AS mergeable,
               array_agg(DISTINCT jsonb_build_array(r.engine_version,r.raw_meta->>'engine_image',
                   r.raw_meta->>'physics_dt',r.origin)::text) AS settings,
               jsonb_agg(jsonb_build_object('run_id',r.run_id,'test',p.test_type,'seed',r.seed,
                   'condition',c.config->>'condition','common_version',c.config->>'common_version',
                   'common_hash',c.config->>'common_hash') ||
                   CASE WHEN starts_with(p.protocol_version,'isaac-extra-') THEN
                          jsonb_build_object('extra_kind',c.config->>'kind','video_status',r.raw_meta->>'video_status')
                        WHEN r.simulator='Isaac Sim' THEN jsonb_build_object('isaac_batch',r.raw_meta->>'batch')
                        ELSE '{}'::jsonb END ORDER BY p.test_type,r.seed,r.run_id) AS runs
            FROM test_runs r JOIN test_cases c USING(case_id) JOIN test_protocols p USING(protocol_id)
            JOIN asset_variants v USING(variant_id) JOIN assets a USING(asset_id)
            WHERE r.source_namespace=ANY(%s) AND v.content_hash IS NOT NULL
            GROUP BY v.variant_id,a.display_name,a.source_object_id ORDER BY a.display_name,min(r.source_namespace),v.variant_id""",
            (namespaces,)).fetchall()
    groups = {}
    for row in rows:
        settings = row.pop('settings')
        name = row.pop('source_object_id')
        eligible = row.pop('mergeable') and len(settings) == 1
        key = (name, row['asset'], row['asset_hash'], settings[0]) if eligible else row['variant_id']
        groups.setdefault(key, []).append(row)
    output = []
    for group in groups.values():
        if len(group) == 1:
            output.extend(group)
            continue
        runs = [{**r, 'source_variant_id': row['variant_id']}
                for row in group for r in row['runs']]
        if not compatible_batches(runs):
            output.extend(group)
            continue
        output.append({**group[0], 'namespace': ', '.join(row['namespace'] for row in group), 'runs': runs})
    return output


def freeze_publication(conn, round_id, variant_id, *, allow_partial=False):
    """Fix one latest opinion per submitted reviewer under the caller's lock."""
    conn.execute('''WITH latest AS (
          SELECT DISTINCT ON (reviewer_id) review_id
          FROM personal_asset_reviews WHERE round_id=%s AND variant_id=%s
          ORDER BY reviewer_id, revision DESC
        ), eligible AS (
          SELECT array_agg(review_id ORDER BY review_id) AS ids FROM latest
          HAVING count(*)>=2 AND (%s OR count(*)=(
            SELECT count(*) FROM asset_review_assignments WHERE round_id=%s AND variant_id=%s))
        )
        INSERT INTO asset_review_publications(round_id,variant_id,review_ids)
        SELECT %s,%s,ids FROM eligible
        ON CONFLICT DO NOTHING''',
        (round_id, variant_id, allow_partial, round_id, variant_id, round_id, variant_id))


def backfill_publications(conn):
    """Existing open rounds may already have every first submission."""
    for target in conn.execute('''SELECT t.round_id,t.variant_id FROM asset_review_targets t
        JOIN asset_review_rounds r USING(round_id) WHERE r.closed_at IS NULL AND NOT r.publication_held
        AND NOT EXISTS (SELECT 1 FROM asset_review_publications p
                        WHERE p.round_id=t.round_id AND p.variant_id=t.variant_id)''').fetchall():
        freeze_publication(conn, target['round_id'], target['variant_id'])


def close_round(settings, round_id, *, hold=False):
    with settings.connect() as conn:
        if not has_publication_schema(conn):
            raise ValueError('먼저 simasset-review init-db를 실행해주세요.')
        if hold:
            row = conn.execute('''UPDATE asset_review_rounds
                SET closed_at=coalesce(closed_at,clock_timestamp()), publication_held=true
                WHERE round_id=%s AND NOT publication_held RETURNING round_id''', (round_id,)).fetchone()
        else:
            # Submitters hold a shared round lock until their insert and any
            # automatic snapshot commit. Closing takes that row exclusively.
            row = conn.execute('''UPDATE asset_review_rounds SET closed_at=clock_timestamp()
                WHERE round_id=%s AND closed_at IS NULL RETURNING round_id''', (round_id,)).fetchone()
        if not row:
            raise ValueError('종료하거나 보류할 해당 회차를 찾을 수 없습니다.')
        if not hold:
            for target in conn.execute('SELECT variant_id FROM asset_review_targets WHERE round_id=%s',
                                       (round_id,)).fetchall():
                freeze_publication(conn, round_id, target['variant_id'], allow_partial=True)


def reopen_round(settings, round_id):
    """Undo a close: accept opinions again and withdraw comparisons the close opened early."""
    with settings.connect() as conn:
        if not has_publication_schema(conn):
            raise ValueError('먼저 simasset-review init-db를 실행해주세요.')
        row = conn.execute('''UPDATE asset_review_rounds SET closed_at=NULL
            WHERE round_id=%s AND closed_at IS NOT NULL AND NOT publication_held RETURNING round_id''',
            (round_id,)).fetchone()
        if not row:
            raise ValueError('다시 열 수 있는 마감된 회차를 찾을 수 없습니다. 보류한 회차는 다시 열 수 없습니다.')
        if conn.execute('''SELECT 1 FROM asset_review_decisions WHERE round_id=%s UNION ALL
            SELECT 1 FROM asset_review_discussions WHERE round_id=%s LIMIT 1''', (round_id, round_id)).fetchone():
            raise ValueError('팀 결론이나 논의가 저장된 회차는 다시 열 수 없습니다.')
        if conn.execute('''SELECT 1 FROM asset_review_targets t
            JOIN asset_review_rounds r USING(round_id)
            JOIN asset_review_targets other ON other.round_id<>t.round_id
                AND (other.variant_id=t.variant_id
                    OR other.runs @> jsonb_build_array(jsonb_build_object('source_variant_id',t.variant_id))
                    OR t.runs @> jsonb_build_array(jsonb_build_object('source_variant_id',other.variant_id))
                    OR EXISTS (SELECT 1 FROM jsonb_array_elements(t.runs) source
                        WHERE source ? 'source_variant_id' AND other.runs @> jsonb_build_array(
                            jsonb_build_object('source_variant_id',source->>'source_variant_id'))))
            JOIN asset_review_rounds o ON o.round_id=other.round_id
            WHERE t.round_id=%s AND (o.closed_at IS NULL OR o.opened_at>r.opened_at) LIMIT 1''',
            (round_id,)).fetchone():
            raise ValueError('같은 에셋에 진행 중이거나 더 나중의 회차가 있어 다시 열 수 없습니다.')
        # Comparisons with every assignee's opinion would have opened anyway; partial ones came from the close.
        conn.execute('''DELETE FROM asset_review_publications p USING asset_review_targets t
            WHERE p.round_id=%s AND t.round_id=p.round_id AND t.variant_id=p.variant_id
              AND cardinality(p.review_ids)<(SELECT count(*) FROM asset_review_assignments a
                  WHERE a.round_id=t.round_id AND a.variant_id=t.variant_id)''', (round_id,))


def assigned(conn, variant_id, round_id, reviewer_id):
    return conn.execute('''SELECT 1 FROM asset_review_assignments
        WHERE round_id=%s AND variant_id=%s AND reviewer_id=%s''',
        (round_id, variant_id, reviewer_id)).fetchone() is not None


def read_my_review_queue(settings, selection, *, include_shared=False):
    """Return all open rounds assigned to this reviewer in one read."""
    with settings.connect() as conn:
        if not enabled(conn):
            raise InvalidSession
        reviewer = selection.check(conn)['reviewer_id']
        return assigned_queues(conn, reviewer, include_shared=include_shared)


def assigned_queues(conn, reviewer, *, include_shared):
    """Use the reviewer authenticated within this transaction."""
    if not has_round_schema(conn):
        return {'rounds': [], **({'shared_available': False} if include_shared else {})}
    rows = conn.execute('''SELECT a.round_id, r.source_namespace, r.rubric_version,
               a.variant_id, asset.display_name AS asset, t.asset_hash,
               EXISTS (SELECT 1 FROM personal_asset_reviews p
                       WHERE p.round_id=a.round_id AND p.variant_id=a.variant_id
                         AND p.reviewer_id=a.reviewer_id) AS submitted
        FROM asset_review_assignments a
        JOIN asset_review_rounds r USING(round_id)
        JOIN asset_review_targets t USING(round_id, variant_id)
        JOIN asset_variants v USING(variant_id)
        JOIN assets asset USING(asset_id)
        WHERE a.reviewer_id=%s AND r.closed_at IS NULL
        ORDER BY r.opened_at DESC, a.round_id, asset.display_name, t.asset_hash, a.variant_id''',
        (reviewer,)).fetchall()
    rounds = {}
    for row in rows:
        round_id = row.pop('round_id')
        namespace = row.pop('source_namespace')
        rubric = row.pop('rubric_version')
        round_info = rounds.setdefault(round_id, {
            'round_id': round_id, 'source_namespace': namespace, 'rubric_version': rubric, 'files': [],
        })
        round_info['files'].append(row)
    result = {'rounds': list(rounds.values())}
    if include_shared:
        result['shared_available'] = shared_available(conn, reviewer)
    return result


def attach_joint_labels(conn, cases):
    """Enrich response copies only. Keep the serialized assignment and integrity checks unchanged."""
    joints = {}
    for target, display in cases:
        fixed = {r['run_id']: r for r in target['runs'] if r['test_type'] == 'joint'}
        for run in display.get('runs', ()):
            if run['run_id'] in fixed:
                joints.setdefault(run['run_id'], []).append((target, fixed[run['run_id']], run))
    if not joints:
        return
    for row in conn.execute("""SELECT r.run_id::text, c.variant_id, v.content_hash, c.config_sha256,
            r.bundle_sha256, r.raw_meta->>'usd_sha256' AS usd_hash,
            jsonb_build_object('joint',c.config->'joint','side',c.config->'side','start',c.config->'start',
                'goal',c.config->'goal','unit',c.config->'unit','motion',r.raw_meta->'joint_motion') AS joint_target
        FROM test_runs r JOIN test_cases c USING(case_id) JOIN asset_variants v USING(variant_id)
        JOIN test_protocols p USING(protocol_id) WHERE p.test_type='joint' AND r.run_id=ANY(%s)""",
                            ([UUID(key) for key in joints],)):
        for target, frozen, run in joints[row['run_id']]:
            if (str(row['variant_id']) == str(target['variant_id'])
                    and row['content_hash'] == target['asset_hash']
                    and row['usd_hash'] in (None, target['asset_hash'])
                    and row['config_sha256'] == frozen['config_sha256']
                    and row['bundle_sha256'] == frozen['bundle_sha256']):
                run.update(asset_version=target['asset_hash'], joint_target=row['joint_target'])


def read_personal_review(settings, variant_id, selection, round_id=None):
    with settings.connect() as conn:
        schema_ready = has_round_schema(conn)
        active = active_round(conn, variant_id) if schema_ready else None
        if not round_id and not active and not (schema_ready and selection.token):
            return {'active': False, 'assignment': None}
        assignment = None
        if selection.token and enabled(conn):
            reviewer = selection.check(conn)['reviewer_id']
            if schema_ready and (round_id or not active):
                info = conn.execute('''SELECT r.round_id, r.source_namespace, r.rubric_version, r.closed_at,
                       t.asset_hash, t.runs
                    FROM asset_review_rounds r JOIN asset_review_targets t USING(round_id)
                    JOIN asset_review_assignments a USING(round_id, variant_id)
                    WHERE t.variant_id=%s AND a.reviewer_id=%s AND (%s::text IS NULL OR r.round_id=%s)
                    ORDER BY r.opened_at DESC, r.round_id LIMIT 1''',
                    (variant_id, reviewer, round_id, round_id)).fetchone()
            else:
                info = active if active and assigned(conn, variant_id, active['round_id'], reviewer) else None
            if info:
                history = conn.execute('''SELECT review_id, revision, outcome, reasons, memo, evidence_ids,
                       coalesce(to_jsonb(p)->'evidence_points', '[]') AS evidence_points,
                       coalesce(to_jsonb(p)->'reason_evidence', '[]') AS reason_evidence, supersedes_review_id, submitted_at
                    FROM personal_asset_reviews p WHERE round_id=%s AND variant_id=%s AND reviewer_id=%s
                    ORDER BY revision DESC''', (info['round_id'], variant_id, reviewer)).fetchall()
                assignment = {**info, 'runs': [dict(run) for run in info['runs']],
                              'history': history, 'rubrics': round_rubrics(conn, info['rubric_version'])}
                attach_joint_labels(conn, [({**info, 'variant_id': variant_id}, assignment)])
        if round_id and not assignment:
            raise ReviewUnavailable
        return {'active': bool(active), 'assignment': assignment}


def check_frozen_run_metadata(conn, variant_id, target, preloaded=None):
    """Require a single common-protocol stamp and unchanged frozen metadata."""
    runs = target['runs']
    check_common_protocol(runs)
    batches = frozen_namespaces(target)
    variants = source_variants(variant_id, runs)
    ids = {run['run_id'] for run in runs}
    if preloaded is None:
        versions, grouped, _ = queue_metadata(conn, [{**target, 'variant_id': variant_id}])
    else:
        versions, grouped, _ = preloaded
    same_version = all(versions.get(v) == target['asset_hash'] for v in variants)
    current = [run for run in selected_runs(grouped, variants, ids) if run['source_namespace'] in batches]
    if not same_version or current != runs:
        raise ArtifactIntegrityError('고정된 근거가 변경되었거나 누락되었습니다. 회차를 확인해주세요.')


# An open later round suppresses old comparisons while it gathers opinions.
SHARED_TARGETS = """FROM asset_review_targets t JOIN asset_review_rounds r USING(round_id)
    JOIN asset_review_assignments a USING(round_id,variant_id)
    JOIN asset_variants v USING(variant_id) JOIN assets asset USING(asset_id)
    LEFT JOIN asset_review_publications p USING(round_id,variant_id)
    WHERE a.reviewer_id=%s AND NOT EXISTS (
        SELECT 1 FROM asset_review_targets newer JOIN asset_review_rounds open_round USING(round_id)
        WHERE (newer.variant_id=t.variant_id OR newer.runs @> jsonb_build_array(
              jsonb_build_object('source_variant_id',t.variant_id)))
            AND newer.round_id<>t.round_id AND open_round.closed_at IS NULL)"""
SHARED_FIELDS = """t.variant_id,t.round_id,r.source_namespace,r.rubric_version,r.closed_at,
    r.publication_held,t.asset_hash,p.review_ids,asset.display_name AS asset,
    t.tableoid AS target_table,t.xmin::text AS target_xid,t.ctid::text AS target_slot"""


def check_shared_evidence(conn, settings, target, *, cached, recheck=False, preloaded=None):
    try:
        check_frozen_run_metadata(conn, target['variant_id'], target, preloaded)
        files = verify_frozen_artifacts(conn, settings.state/'objects', target['runs'], cached=cached,
                                        file_index=preloaded[2] if preloaded is not None else None)
        if recheck:
            # Files or their associations can change while the other fixed files are hashed.
            check_frozen_run_metadata(conn, target['variant_id'], target)
            recheck_verified_artifacts(conn, files)
    except MixedCommonProtocol:
        return {'status': 'evidence_required', 'evidence_issue': 'mixed_common_protocol'}
    except ArtifactIntegrityError:
        return {'status': 'evidence_required'}
    return None


def shared_result(target, evidence_issue, *, include_evidence):
    if evidence_issue:
        return evidence_issue
    if target['publication_held'] or not target['review_ids']:
        return {'status': 'awaiting_more' if target['closed_at'] else 'evaluating'}
    reviews = target['reviews'] or []
    if len(reviews) != len(target['review_ids']) or len(reviews) < 2:
        return {'status': 'evidence_required'}
    counts = Counter(review['outcome'] for review in reviews)
    if counts['pass'] and counts['fail']:
        status = 'mixed'
    elif counts['inconclusive']:
        status = 'hold'
    elif len({frozenset(review['reasons']) for review in reviews}) > 1:
        status = 'different_reasons'
    else:
        status = 'agreement'
    result = {'status': status, 'outcomes': {outcome: counts[outcome] for outcome in OUTCOMES}}
    if include_evidence:
        result.update(shared_evidence(target['runs'], reviews, closed=bool(target['closed_at'])))
    return result


def evidence_channel(run, artifact):
    if artifact['artifact_type'] == 'video':
        return 'video'
    if artifact['artifact_type'] == 'trajectory':
        if artifact['filename'] == 'soft_steps.csv' and run.get('extra_kind') in ('surface', 'volume'):
            return 'soft'
        channel = TIMESERIES_CHANNELS.get(artifact['filename'])
        if channel in ('asset', run['test_type']):
            return channel


def condition_reason(run):
    """The asset-level reason naming this run's test condition, e.g. "drop:base"."""
    return f"{run['test_type']}:{run.get('condition') or ''}"


def submitted_evidence(review, pinned):
    """Resolve only this frozen opinion's selected files and valid recorded points."""
    selected, points = review['evidence_ids'], review['evidence_points']
    if not isinstance(selected, list) or not isinstance(points, list):
        return
    times = {}
    for point in points:
        if not isinstance(point, dict) or not isinstance(point.get('artifact_id'), str):
            return
        artifact_id = point['artifact_id']
        # Ambiguous or malformed times must not become untimed links.
        times[artifact_id] = None if artifact_id in times else point.get('seconds')
    for artifact_id in dict.fromkeys(item for item in selected if isinstance(item, str) and item in pinned):
        _, run, artifact = pinned[artifact_id]
        seconds = times.get(artifact_id)
        channel = evidence_channel(run, artifact)
        if artifact_id in times and (not channel or type(seconds) not in (int, float)
                                     or not 0 <= seconds <= MAX_EVIDENCE_SECONDS):
            continue
        yield artifact_id, seconds, channel


def shared_evidence(runs, reviews, *, closed=False):
    reason_counts = Counter(reason for review in reviews for reason in review['reasons'])
    run_reason = {item['artifact_id']: condition_reason(run) for run in runs for item in run['artifacts']}
    pinned = {item['artifact_id']: (order, run, item) for order, run in enumerate(runs) for item in run['artifacts']}
    references, cited, scenes, opinions = {}, Counter(), {}, []
    for review in reviews:
        counted = set()
        evidence_points, reason_evidence, cited_by_review = [], [], set()
        marks, explicit = {}, {}
        for artifact_id, seconds, channel in submitted_evidence(review, pinned):
            # Legacy evidence chosen under a condition reason belongs to that reason only.
            own = run_reason.get(artifact_id)
            marks[(artifact_id, seconds, channel)] = {own} if own in review['reasons'] else set(review['reasons'])
        for link in review.get('reason_evidence') or []:
            artifact_id, seconds, reason = link['artifact_id'], link['seconds'], link['reason']
            if artifact_id not in pinned or reason not in review['reasons']:
                continue
            _, run, artifact = pinned[artifact_id]
            channel = evidence_channel(run, artifact)
            if link['run_id'] != run['run_id'] or (seconds is not None and (
                    not channel or type(seconds) not in (int, float) or not 0 <= seconds <= MAX_EVIDENCE_SECONDS)):
                continue
            reason_evidence.append(link)
            explicit.setdefault((artifact_id, seconds, channel), set()).add(reason)
        marks.update(explicit)
        for (artifact_id, seconds, channel), reasons in marks.items():
            order, run, item = pinned[artifact_id]
            if closed:
                evidence_points.append({'run_id': run['run_id'], 'artifact_id': artifact_id, 'seconds': seconds})
            references.setdefault(artifact_id, {}).setdefault(seconds, set()).update(reasons)
            if artifact_id not in cited_by_review:
                cited[artifact_id] += 1
                cited_by_review.add(artifact_id)
            if not channel:
                continue  # meta.json, plot.png and the like stay in the fixed file list only
            # Both clips of one run share a timeline, so the same second is one scene.
            key = (run['run_id'], 'video' if channel == 'video' else artifact_id, seconds)
            scene = scenes.setdefault(key, {'order': order, 'run_id': run['run_id'], 'seconds': seconds,
                                            'artifacts': set(), 'reasons': set(), 'reviews': 0})
            scene['artifacts'].add((item['filename'] != 'clip_visual.mp4', artifact_id))
            scene['reasons'].update(reasons)
            if key not in counted:
                counted.add(key)
                scene['reviews'] += 1
        if closed:
            opinions.append({**review['author'], 'outcome': review['outcome'], 'reasons': review['reasons'],
                             'evidence_points': evidence_points, 'reason_evidence': reason_evidence})

    def artifacts_for(run):
        for item in run['artifacts']:
            marks = references.get(item['artifact_id'], {})
            yield {
                **{field: item[field] for field in ('artifact_id', 'filename', 'artifact_type')},
                'channel': evidence_channel(run, item),
                'cited': cited[item['artifact_id']],
                'references': [{'seconds': seconds, 'reasons': sorted(reasons)}
                               for seconds, reasons in sorted(marks.items(), key=lambda mark: (
                                   mark[0] is not None, mark[0] if mark[0] is not None else 0))],
            }

    return {
        **({'opinions': opinions} if closed else {}),
        'reasons': [{'reason': reason, 'count': count} for reason, count in sorted(reason_counts.items())],
        'without_structured_reason': sum(not review['reasons'] for review in reviews),
        # Most-cited first; ties keep the pinned run order, then timed scenes by time.
        'scenes': [
            {'run_id': scene['run_id'], 'seconds': scene['seconds'], 'reviews': scene['reviews'],
             'artifact_ids': [artifact_id for _, artifact_id in sorted(scene['artifacts'])],
             'reasons': sorted(scene['reasons'])}
            for scene in sorted(scenes.values(), key=lambda scene: (
                -scene['reviews'], scene['order'], scene['seconds'] is None,
                scene['seconds'] if scene['seconds'] is not None else 0))
        ],
        'runs': [
            {**{field: run[field] for field in ('run_id', 'test_type', 'condition', 'seed', 'common_hash')},
             **({k: run[k] for k in ('source_variant_id', 'source_namespace', 'isaac_batch', 'protocol_version')}
                if run.get('source_variant_id') else {}),
             **({k: run[k] for k in ('extra_kind', 'video_status', 'replay_kind', 'source_status', 'execution_status')}
                if run.get('extra_kind') else {}),
             'artifacts': list(artifacts_for(run))}
            for run in runs
        ],
    }


def shared_reviewer(conn, selection):
    if not enabled(conn):
        raise InvalidSession
    return selection.check(conn)['reviewer_id']


def frozen_evidence(target):
    return target['source_namespace'], target['asset_hash'], target['runs']


def read_shared_cases(settings, selection, scope, params, *, limit, cached=False, include_evidence=False, connection=None):
    # Read publication state and its immutable opinions in the same final SQL snapshot.
    opinion_fields = "'outcome',opinion.outcome,'reasons',opinion.reasons"
    opinion_join, opinion_order = '', ''
    if include_evidence:
        opinion_fields += """,'evidence_ids',opinion.evidence_ids,
            'evidence_points',coalesce(to_jsonb(opinion)->'evidence_points','[]'),
            'reason_evidence',coalesce(to_jsonb(opinion)->'reason_evidence','[]'),
            'author',CASE WHEN r.closed_at IS NOT NULL THEN
                jsonb_build_object('reviewer_id',opinion.reviewer_id,'reviewer_name',rv.name,'memo',opinion.memo)
            END"""
        opinion_join = ' JOIN reviewers rv ON rv.reviewer_id=opinion.reviewer_id'
        opinion_order = """ ORDER BY
            CASE WHEN r.closed_at IS NOT NULL THEN
                CASE opinion.outcome WHEN 'fail' THEN 0 WHEN 'inconclusive' THEN 1 ELSE 2 END END,
            CASE WHEN r.closed_at IS NOT NULL THEN rv.name END"""
    publication = f""", CASE WHEN NOT r.publication_held AND p.review_ids IS NOT NULL THEN (
        SELECT jsonb_agg(jsonb_build_object({opinion_fields}){opinion_order})
        FROM personal_asset_reviews opinion{opinion_join}
        WHERE opinion.round_id=t.round_id AND opinion.variant_id=t.variant_id
          AND opinion.review_id=ANY(p.review_ids)) END AS reviews """
    query = SHARED_TARGETS + scope

    with (nullcontext(connection) if connection is not None else settings.connect()) as conn:
        # File checks run between short authorization transactions; their SELECTs
        # do not leave session, asset, or round locks open while reading bytes.
        if not conn.autocommit:
            conn.autocommit = True
        with conn.transaction():
            reviewer = shared_reviewer(conn, selection)
            if not has_publication_schema(conn):
                return [], False, False
            rows = conn.execute('SELECT ' + SHARED_FIELDS + ',t.runs ' + query, (reviewer, *params)).fetchall()
        if not rows:
            return [], False, False

        checked = {}

        # Compare PostgreSQL tuple versions only within this request. An update,
        # replacement or table rewrite forces a fresh read of the frozen JSONB.
        # Publication, assignments and reviewer access are always read again.
        def version(target):
            return (target['target_table'], target['target_xid'], target['target_slot'],
                    target['source_namespace'], target['asset_hash'])

        def verified(target):
            key = target['round_id'], target['variant_id']
            return key in checked and checked[key][0] == version(target)

        # A new round or a shifted page can introduce new evidence during a check.
        # Retry once on the current page and omit any still-unverified cases.
        for attempt in range(2):
            pending = [target for target in rows[:limit] if not verified(target)]
            metadata = queue_metadata(conn, pending) if not include_evidence and len(pending) > 1 else None
            for target in pending:
                issue = check_shared_evidence(conn, settings, target, cached=cached,
                                              recheck=include_evidence, preloaded=metadata)
                checked[target['round_id'], target['variant_id']] = version(target), issue, target['runs']
            with conn.transaction():
                if shared_reviewer(conn, selection) != reviewer:
                    raise InvalidSession
                rows = conn.execute('SELECT ' + SHARED_FIELDS + publication + query,
                                    (reviewer, *params)).fetchall()
                if all(verified(target) for target in rows[:limit]):
                    break
                if not attempt:
                    rows = conn.execute('SELECT ' + SHARED_FIELDS + ',t.runs ' + query,
                                        (reviewer, *params)).fetchall()

        if include_evidence:
            for target in rows[:limit]:
                if verified(target):
                    target['runs'] = checked[target['round_id'], target['variant_id']][2]
        cases = [(target, shared_result(target, checked[target['round_id'], target['variant_id']][1],
                                       include_evidence=include_evidence))
                 for target in rows[:limit] if verified(target)]
        if include_evidence:
            attach_joint_labels(conn, cases)
    return cases, bool(rows), len(rows) > limit


# Outcome counts of the frozen opinions, only once the comparison is public.
# Unpublished, held and single-opinion cases sort after every public case.
SHARED_FAILS = """(SELECT count(*) FILTER (WHERE opinion.outcome='fail') FROM personal_asset_reviews opinion
    WHERE opinion.round_id=t.round_id AND opinion.variant_id=t.variant_id AND opinion.review_id=ANY(p.review_ids))"""
SHARED_PUBLIC = 'NOT r.publication_held AND cardinality(p.review_ids)>=2'
SHARED_ORDER = ' ORDER BY r.opened_at DESC,t.round_id,asset.display_name,t.variant_id'
def fail_ratio_order(direction):
    return (f' ORDER BY CASE WHEN {SHARED_PUBLIC} THEN {SHARED_FAILS}::float/cardinality(p.review_ids) END'
            f' {direction} NULLS LAST, CASE WHEN {SHARED_PUBLIC} THEN {SHARED_FAILS} END {direction} NULLS LAST,'
            + SHARED_ORDER.removeprefix(' ORDER BY '))


SHARED_SORTS = {'default': SHARED_ORDER, 'fail_ratio': fail_ratio_order('DESC'),
                'fail_ratio_asc': fail_ratio_order('ASC')}


SHARED_DECIDED = '''EXISTS (SELECT 1 FROM asset_review_decisions decided
    WHERE decided.round_id=t.round_id AND decided.variant_id=t.variant_id)'''
# A held round hides its outcome, so filtering by outcome only covers public cases.
SHARED_DECIDED_AS = f'''{SHARED_PUBLIC} AND EXISTS (SELECT 1 FROM asset_review_decisions decided
    JOIN asset_judgments judgment USING(judgment_id)
    WHERE decided.round_id=t.round_id AND decided.variant_id=t.variant_id AND judgment.outcome=%s)'''


def shared_available(conn, reviewer):
    return has_publication_schema(conn) and bool(conn.execute(
        'SELECT 1 ' + SHARED_TARGETS + ' LIMIT 1', (reviewer,)).fetchone())


def read_shared_queue(settings, selection, offset, limit, sort='default', search='', decision='all'):
    if not limit:
        with settings.connect() as conn:
            reviewer = shared_reviewer(conn, selection)
            available = shared_available(conn, reviewer)
        return {'available': bool(available), 'files': [], 'has_more': False}
    with settings.connect() as conn:
        conn.autocommit = True
        decisions = has_decision_schema(conn)
        where, params = '', []
        if decision != 'all':
            if not decisions:
                where = '' if decision == 'undecided' else ' AND false'
            elif decision in ('decided', 'undecided'):
                where = (' AND ' if decision == 'decided' else ' AND NOT ') + SHARED_DECIDED
            else:
                where = ' AND ' + SHARED_DECIDED_AS
                params.append(decision)
        if search:
            where += ' AND strpos(lower(asset.display_name), lower(%s))>0'
            params.append(search)
        scope = where + SHARED_SORTS[sort] + ' OFFSET %s LIMIT %s'
        cases, available, has_more = read_shared_cases(
            settings, selection, scope, (*params, offset, limit+1), limit=limit, cached=True, connection=conn)
        decided = {}
        if decisions and cases:
            decided = {(row['round_id'], row['variant_id']): row['outcome'] for row in conn.execute(
                '''SELECT d.round_id,d.variant_id,j.outcome FROM asset_review_decisions d
                JOIN asset_judgments j USING(judgment_id) WHERE d.variant_id=ANY(%s)''',
                ([target['variant_id'] for target, _ in cases],)).fetchall()}
    files = [{key: target[key] for key in ('round_id', 'variant_id', 'asset', 'asset_hash')} |
             {key: result[key] for key in ('status', 'outcomes') if key in result} |
             {'decided': (target['round_id'], target['variant_id']) in decided,
              'decision_outcome': decided.get((target['round_id'], target['variant_id']))
              if 'outcomes' in result else None} for target, result in cases]
    return {'available': available, 'files': files, 'has_more': has_more}


def read_shared_detail(settings, variant_id, round_id, selection, *, summary=False):
    cases, _, _ = read_shared_cases(
        settings, selection, ' AND t.variant_id=%s AND t.round_id=%s', (variant_id, round_id),
        limit=1, include_evidence=not summary)
    if cases:
        target, result = cases[0]
        if 'outcomes' in result and not summary:
            with settings.connect() as conn:
                result['rubrics'] = round_rubrics(conn, target['rubric_version'])
        return {key: target[key] for key in ('round_id', 'asset', 'asset_hash', 'rubric_version')} | result
    if summary:
        return {'status': 'evaluating'}
    raise ReviewUnavailable


def read_publication(settings, variant_id, round_id, selection):
    result = read_shared_detail(settings, variant_id, round_id, selection, summary=True)
    if 'outcomes' in result:
        return {'state': 'published', 'outcomes': result['outcomes']}
    return {'state': 'evidence_required' if result['status'] == 'evidence_required' else 'waiting'}


def save_personal_review(settings, variant_id, selection, data):
    with settings.connect() as conn:
        if not enabled(conn):
            raise InvalidSession
        reviewer = selection.check(conn)['reviewer_id']
        lock_asset(conn, variant_id)
        if not has_round_schema(conn):
            raise ReviewUnavailable
        target = active_round(conn, variant_id, lock=True)
        if not target or target['round_id'] != data.round_id:
            if not assigned(conn, variant_id, data.round_id, reviewer):
                raise ReviewUnavailable
            raise ValueError('평가 회차가 변경되었거나 종료되었습니다. 화면을 다시 불러와 주세요.')
        if not assigned(conn, variant_id, target['round_id'], reviewer):
            raise ReviewUnavailable
        if not has_publication_schema(conn):
            raise ValueError('독립 평가 DB를 먼저 초기화해주세요.')

        runs = target['runs']
        evidence = sorted({str(item) for item in data.evidence_ids})
        points = sorted(({'artifact_id': str(point.artifact_id), 'seconds': point.seconds}
                         for point in data.evidence_points), key=lambda point: point['artifact_id'])
        pinned = {item['artifact_id']: (run, evidence_channel(run, item))
                  for run in runs for item in run['artifacts']}
        channels = {artifact_id: channel for artifact_id, (_, channel) in pinned.items()}
        links = sorted((link.model_dump(mode='json') for link in data.reason_evidence),
                       key=lambda link: (link['reason'], link['run_id'], link['artifact_id'],
                                         link['seconds'] is not None, link['seconds'] or 0))
        for link in links:
            run, channel = pinned.get(link['artifact_id'], (None, None))
            if not run or run['run_id'] != link['run_id'] or (link['seconds'] is not None and not channel):
                raise ValueError('사유의 근거는 같은 회차에 고정된 실행과 파일이어야 하며, 지원되는 파일에만 시점을 기록할 수 있습니다.')
            if ':' in link['reason'] and condition_reason(run) != link['reason']:
                raise ValueError('검사 조건 사유는 같은 조건의 실행에만 연결할 수 있습니다.')
        if any(point['artifact_id'] not in evidence or not channels.get(point['artifact_id']) for point in points):
            raise ValueError('시점은 선택한 영상이나 지원되는 시계열에만 기록할 수 있습니다.')
        conditions = {condition_reason(run) for run in runs if run.get('execution_status') == 'completed'}
        if any(':' in reason and reason not in conditions for reason in data.reasons):
            raise ValueError('사유는 이 회차에서 실행된 검사 조건에서만 고를 수 있습니다.')
        known = {rubric['rubric_id'] for rubric in round_rubrics(conn, target['rubric_version'])}
        if any(':' not in reason and reason not in known | LEGACY_REASONS | {OTHER_REASON} for reason in data.reasons):
            raise ValueError('사유는 이 회차의 루브릭에서만 고를 수 있습니다.')
        check_frozen_run_metadata(conn, variant_id, target)
        columns = {row['attname'] for row in conn.execute("""SELECT attname FROM pg_attribute
            WHERE attrelid='personal_asset_reviews'::regclass
            AND attname IN ('evidence_points', 'reason_evidence') AND NOT attisdropped""").fetchall()}
        if 'evidence_points' not in columns or (links and 'reason_evidence' not in columns):
            raise ValueError('독립 평가 DB를 먼저 초기화해주세요.')

        scope = (target['round_id'], variant_id, reviewer)
        latest = conn.execute('''SELECT review_id, revision, outcome, reasons, memo, evidence_ids, evidence_points,
            coalesce(to_jsonb(p)->'reason_evidence', '[]') AS reason_evidence FROM personal_asset_reviews p
            WHERE round_id=%s AND variant_id=%s AND reviewer_id=%s
            ORDER BY revision DESC LIMIT 1''', scope).fetchone()
        if (latest['review_id'] if latest else None) != data.supersedes_review_id:
            raise ValueError('내 판정이 이미 변경됐습니다. 최신 내용을 다시 읽고 수정해주세요.')
        if latest and (latest['outcome'], latest['reasons'], latest['memo'], latest['evidence_ids'],
                       latest['evidence_points'], latest['reason_evidence']) == (
                data.outcome, data.reasons, data.memo, evidence, points, links):
            raise ValueError('이전 제출과 같은 내용입니다.')

        verify_frozen_artifacts(conn, settings.state/'objects', runs,
                                sorted(set(evidence) | {link['artifact_id'] for link in links}))
        # The lock may have taken time. Recheck expiry before writing.
        selection.check(conn, touch=True)
        review_id = uuid4()
        revision = latest['revision'] + 1 if latest else 1
        column = ', reason_evidence' if 'reason_evidence' in columns else ''
        slot = ', %s' if column else ''
        values = (review_id, *scope, revision, data.outcome, Jsonb(data.reasons), data.memo,
                  Jsonb(evidence), Jsonb(points), data.supersedes_review_id)
        conn.execute(f'''INSERT INTO personal_asset_reviews
            (review_id, round_id, variant_id, reviewer_id, revision, outcome, reasons, memo,
             evidence_ids, evidence_points, supersedes_review_id{column})
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s{slot})''',
            (*values, Jsonb(links)) if column else values)
        freeze_publication(conn, target['round_id'], variant_id)
        return {'review_id': review_id, 'revision': revision}
