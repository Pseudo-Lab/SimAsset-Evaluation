"""Round administration and private append-only asset assessments."""
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .artifacts import verify_frozen_artifacts
from .bundle import uid
from .reviewers import InvalidSession, enabled

ROUND_ID_PATTERN = r'^[a-z0-9][a-z0-9_-]{0,63}$'


class ReviewUnavailable(Exception):
    """The requested assignment is unavailable to this reviewer."""


class Target(BaseModel):
    model_config = ConfigDict(extra='forbid')

    variant_id: UUID
    asset_hash: str = Field(pattern=r'^[a-f0-9]{64}$')
    run_ids: list[UUID] = Field(min_length=1)
    reviewers: list[str] = Field(min_length=1)

    @model_validator(mode='after')
    def check_duplicates(self):
        if len(set(self.run_ids)) != len(self.run_ids) or len(set(self.reviewers)) != len(self.reviewers):
            raise ValueError('실행 또는 평가자 배정이 중복됐습니다.')
        return self


class RoundManifest(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)

    schema_version: Literal[1]
    round_id: str = Field(pattern=ROUND_ID_PATTERN)
    source_namespace: str = Field(min_length=1, max_length=128)
    rubric_version: str = Field(min_length=1, max_length=100)
    targets: list[Target] = Field(min_length=1)

    @field_validator('source_namespace', 'rubric_version')
    @classmethod
    def printable(cls, value):
        if not value.isprintable():
            raise ValueError('실행 묶음과 평가 기준에 제어 문자를 쓸 수 없습니다.')
        return value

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


def guard_representative(conn, variant_id):
    if has_round_schema(conn) and active_round(conn, variant_id):
        raise ValueError('개인 평가 회차가 진행 중인 에셋입니다. 화면을 다시 불러와 주세요.')


def frozen_runs(conn, variant_id, namespace, run_ids):
    """The exact imported results and artifact hashes that constitute the assignment."""
    runs = conn.execute('''SELECT r.run_id::text, r.source_run_id, r.source_namespace,
           r.seed, r.bundle_sha256, r.source_status, r.execution_status, r.harness_commit,
           p.test_type, p.protocol_version, c.config_sha256, c.config->>'condition' AS condition,
           c.config->>'common_version' AS common_version,
           nullif(lower(c.config->>'common_hash'), '') AS common_hash
        FROM test_runs r JOIN test_cases c USING(case_id) JOIN test_protocols p USING(protocol_id)
        WHERE c.variant_id=%s AND r.source_namespace=%s AND r.run_id=ANY(%s)
        ORDER BY p.test_type, condition, r.seed, r.run_id''',
        (variant_id, namespace, run_ids)).fetchall()
    artifacts = conn.execute('''SELECT run_id::text, artifact_id::text, filename, artifact_type, sha256
        FROM run_artifacts WHERE run_id=ANY(%s) ORDER BY run_id, filename''', (run_ids,)).fetchall()
    by_run = {run['run_id']: [] for run in runs}
    for artifact in artifacts:
        if artifact['run_id'] in by_run:
            by_run[artifact['run_id']].append(artifact)
    for run in runs:
        run['artifacts'] = by_run[run['run_id']]
    return runs


def apply_round(settings, manifest):
    with settings.connect() as conn:
        if not has_round_schema(conn):
            raise ValueError('먼저 simasset-review init-db를 실행해주세요.')
        if not enabled(conn):
            raise ValueError('먼저 평가자 선택 명단을 적용해주세요.')
        # A fixed lock order also serializes two operators with overlapping manifests.
        for target in sorted(manifest.targets, key=lambda target: target.variant_id):
            lock_asset(conn, target.variant_id)
        created = conn.execute('''INSERT INTO asset_review_rounds(round_id,source_namespace,rubric_version)
            VALUES (%s,%s,%s) ON CONFLICT DO NOTHING RETURNING round_id''',
            (manifest.round_id, manifest.source_namespace, manifest.rubric_version)).fetchone()
        if not created:
            raise ValueError('이미 사용한 회차 ID입니다. 새 회차 ID를 지정해주세요.')
        for target in manifest.targets:
            if active_round(conn, target.variant_id):
                raise ValueError(f'이미 진행 중인 에셋 파일입니다 ({target.variant_id}).')
            variant = conn.execute('SELECT content_hash FROM asset_variants WHERE variant_id=%s',
                                   (target.variant_id,)).fetchone()
            if not variant or variant['content_hash'] != target.asset_hash:
                raise ValueError(f'에셋 파일 ID 또는 해시를 확인해주세요 ({target.variant_id}).')
            runs = frozen_runs(conn, target.variant_id, manifest.source_namespace, target.run_ids)
            if len(runs) != len(target.run_ids):
                raise ValueError(f'실행이 지정한 에셋 파일 또는 실행 묶음에 속하지 않습니다 ({target.variant_id}).')
            roster = conn.execute('SELECT reviewer_id FROM reviewers WHERE active AND reviewer_id=ANY(%s)',
                                  (target.reviewers,)).fetchall()
            if len(roster) != len(target.reviewers):
                raise ValueError(f'활성 명단에 없는 평가자가 배정됐습니다 ({target.variant_id}).')
            conn.execute('INSERT INTO asset_review_targets VALUES (%s,%s,%s,%s)',
                         (manifest.round_id, target.variant_id, target.asset_hash, Jsonb(runs)))
            for reviewer_id in target.reviewers:
                conn.execute('INSERT INTO asset_review_assignments VALUES (%s,%s,%s)',
                             (manifest.round_id, target.variant_id, reviewer_id))


def close_round(settings, round_id):
    with settings.connect() as conn:
        if not has_round_schema(conn):
            raise ValueError('먼저 simasset-review init-db를 실행해주세요.')
        row = conn.execute('''UPDATE asset_review_rounds SET closed_at=clock_timestamp()
            WHERE round_id=%s AND closed_at IS NULL RETURNING round_id''', (round_id,)).fetchone()
        if not row:
            raise ValueError('진행 중인 해당 회차를 찾을 수 없습니다.')


def assigned(conn, variant_id, round_id, reviewer_id):
    return conn.execute('''SELECT 1 FROM asset_review_assignments
        WHERE round_id=%s AND variant_id=%s AND reviewer_id=%s''',
        (round_id, variant_id, reviewer_id)).fetchone() is not None


def read_my_review_queue(settings, selection):
    """Return all open rounds assigned to this reviewer in one read."""
    with settings.connect() as conn:
        if not enabled(conn):
            raise InvalidSession
        reviewer = selection.check(conn)['reviewer_id']
        if not has_round_schema(conn):
            return {'rounds': []}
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
        return {'rounds': list(rounds.values())}


def read_personal_review(settings, variant_id, selection, round_id=None):
    with settings.connect() as conn:
        schema_ready = has_round_schema(conn)
        active = active_round(conn, variant_id) if schema_ready else None
        if not round_id and not active:
            return {'active': False, 'assignment': None}
        assignment = None
        if selection.token and enabled(conn):
            reviewer = selection.check(conn)['reviewer_id']
            if round_id and schema_ready:
                info = conn.execute('''SELECT r.round_id, r.source_namespace, r.rubric_version, r.closed_at,
                       t.asset_hash, t.runs
                    FROM asset_review_rounds r JOIN asset_review_targets t USING(round_id)
                    JOIN asset_review_assignments a USING(round_id, variant_id)
                    WHERE t.variant_id=%s AND r.round_id=%s AND a.reviewer_id=%s''',
                    (variant_id, round_id, reviewer)).fetchone()
            else:
                info = active if active and assigned(conn, variant_id, active['round_id'], reviewer) else None
            if info:
                history = conn.execute('''SELECT review_id, revision, outcome, reasons, memo, evidence_ids,
                       supersedes_review_id, submitted_at
                    FROM personal_asset_reviews WHERE round_id=%s AND variant_id=%s AND reviewer_id=%s
                    ORDER BY revision DESC''', (info['round_id'], variant_id, reviewer)).fetchall()
                assignment = {**info, 'history': history}
        if round_id and not assignment:
            raise ReviewUnavailable
        return {'active': bool(active), 'assignment': assignment}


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

        runs = target['runs']
        evidence = sorted({str(item) for item in data.evidence_ids})
        variant = conn.execute('SELECT content_hash FROM asset_variants WHERE variant_id=%s',
                               (variant_id,)).fetchone()
        current_runs = frozen_runs(conn, variant_id, target['source_namespace'],
                                  [UUID(run['run_id']) for run in runs])
        if variant['content_hash'] != target['asset_hash'] or current_runs != runs:
            raise ValueError('고정된 근거가 변경되었거나 누락되었습니다. 회차를 확인해주세요.')

        scope = (target['round_id'], variant_id, reviewer)
        latest = conn.execute('''SELECT review_id, revision, outcome, reasons, memo, evidence_ids FROM personal_asset_reviews
            WHERE round_id=%s AND variant_id=%s AND reviewer_id=%s
            ORDER BY revision DESC LIMIT 1''', scope).fetchone()
        if (latest['review_id'] if latest else None) != data.supersedes_review_id:
            raise ValueError('내 판정이 이미 변경됐습니다. 최신 내용을 다시 읽고 수정해주세요.')
        if latest and (latest['outcome'], latest['reasons'], latest['memo'], latest['evidence_ids']) == (
                data.outcome, data.reasons, data.memo, evidence):
            raise ValueError('이전 제출과 같은 내용입니다.')

        verify_frozen_artifacts(conn, settings.state/'objects', runs, evidence)
        # The lock may have taken time. Recheck expiry before writing.
        selection.check(conn, touch=True)
        review_id = uuid4()
        revision = latest['revision'] + 1 if latest else 1
        conn.execute('''INSERT INTO personal_asset_reviews
            (review_id, round_id, variant_id, reviewer_id, revision, outcome, reasons, memo,
             evidence_ids, supersedes_review_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
            (review_id, *scope, revision, data.outcome, Jsonb(data.reasons), data.memo,
             Jsonb(evidence), data.supersedes_review_id))
        return {'review_id': review_id, 'revision': revision}
