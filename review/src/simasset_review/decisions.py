"""Record a confirmed team conclusion in the existing asset judgment history."""
from uuid import uuid4

from psycopg.types.json import Jsonb

from .artifacts import ArtifactIntegrityError, recheck_verified_artifacts, verify_frozen_artifacts
from .db import insert_judgment, latest_asset_judgment_id
from .independent_reviews import (
    ReviewUnavailable, check_frozen_run_metadata, evidence_channel, frozen_evidence, has_decision_schema, lock_asset, shared_reviewer,
)

from .rubrics import attach_rubrics, rubric_options


class DecisionForbidden(Exception):
    """Kept for the API's error mapping; assignees are checked in decision_target."""


def decision_target(conn, variant_id, round_id, reviewer_id, *, lock=False):
    query = """SELECT t.*,r.closed_at,r.publication_held,r.source_namespace,r.rubric_version,
           p.frozen_at,p.review_ids,recorder.name AS recorder_name,recorder.active AS recorder_active,
           d.judgment_id, t.round_id=(
               SELECT newer.round_id FROM asset_review_targets newer JOIN asset_review_rounds rr USING(round_id)
               WHERE (newer.variant_id=t.variant_id OR newer.runs @> jsonb_build_array(
                  jsonb_build_object('source_variant_id',t.variant_id))) ORDER BY rr.opened_at DESC,rr.round_id DESC LIMIT 1
           ) AS latest_round
        FROM asset_review_targets t JOIN asset_review_rounds r USING(round_id)
        JOIN asset_review_assignments a USING(round_id,variant_id)
        LEFT JOIN asset_review_publications p USING(round_id,variant_id)
        LEFT JOIN asset_review_decisions d USING(round_id,variant_id)
        LEFT JOIN reviewers recorder ON recorder.reviewer_id=t.recorder_id
        WHERE t.variant_id=%s AND t.round_id=%s AND a.reviewer_id=%s
          AND NOT EXISTS (SELECT 1 FROM asset_review_targets other
              JOIN asset_review_rounds active USING(round_id)
              WHERE (other.variant_id=t.variant_id OR other.runs @> jsonb_build_array(
                   jsonb_build_object('source_variant_id',t.variant_id)))
                   AND other.round_id<>t.round_id AND active.closed_at IS NULL)"""
    if lock:
        query += ' FOR SHARE OF r'
    return conn.execute(query, (variant_id, round_id, reviewer_id)).fetchone()


def discussion_history(conn, variant_id, round_id):
    return conn.execute("""SELECT discussion_id, note, recorder_name, recorded_at
        FROM asset_review_discussions WHERE variant_id=%s AND round_id=%s
        ORDER BY recorded_at DESC,discussion_id DESC""", (variant_id, round_id)).fetchall()


def decision_state(settings, variant_id, round_id, selection):
    with settings.connect() as conn:
        reviewer_id = shared_reviewer(conn, selection)
        if not has_decision_schema(conn):
            return {'available': False}
        lock_asset(conn, variant_id)
        target = decision_target(conn, variant_id, round_id, reviewer_id, lock=True)
        if not target:
            raise ReviewUnavailable
        ready = bool(target['closed_at'] and not target['publication_held'] and target['review_ids'])
        # Any assignee of the closed round may record; the first confirmation wins.
        can_record = bool(ready and target['latest_round'] and not target['judgment_id'])
        if can_record:
            try:
                check_frozen_run_metadata(conn, variant_id, target)
            except ArtifactIntegrityError:
                can_record = False
        discussions = discussion_history(conn, variant_id, round_id) if ready else []
        decision = None
        if ready and target['judgment_id']:
            decision = conn.execute("""SELECT judgment_id,outcome,reviewer,details,reviewed_at
                FROM asset_judgments WHERE judgment_id=%s""", (target['judgment_id'],)).fetchone()
            attach_rubrics(conn, [decision])
        return {
            'available': True, 'closed_at': target['closed_at'], 'recorder_name': target['recorder_name'],
            'can_record': can_record, 'decision': decision, 'discussions': discussions,
            'latest_round': target['latest_round'],
            'publication_at': target['frozen_at'] if can_record else None,
            'latest_judgment_id': latest_asset_judgment_id(conn, variant_id) if can_record else None,
            'followup_reviewers': conn.execute("""SELECT r.reviewer_id,r.name
                FROM asset_review_assignments a JOIN reviewers r USING(reviewer_id)
                WHERE a.round_id=%s AND a.variant_id=%s AND r.active ORDER BY r.name""",
                (round_id, variant_id)).fetchall() if can_record else [],
            'rubrics': rubric_options(conn) if can_record else [],
        }


def decision_evidence(target, data):
    files = {item['artifact_id']: (run, item) for run in target['runs'] for item in run['artifacts']}
    points = {str(point.artifact_id): point.seconds for point in data.evidence_points}
    selected = {str(artifact_id) for artifact_id in data.evidence_ids}
    if not selected <= files.keys() or not points.keys() <= selected:
        raise ValueError('회차에 고정된 실행의 근거만 선택할 수 있습니다.')
    evidence = []
    for artifact_id in sorted(selected):
        run, artifact = files[artifact_id]
        channel = evidence_channel(run, artifact)
        if artifact_id in points and not channel:
            raise ValueError('시점은 선택한 영상이나 지원되는 시계열에만 기록할 수 있습니다.')
        evidence.append({**artifact, 'channel': channel, 'seconds': points.get(artifact_id),
                         'test_type': run['test_type'], 'condition': run['condition'], 'seed': run['seed'],
                         'bundle_sha256': run['bundle_sha256'], 'common_version': run['common_version'],
                         'common_hash': run['common_hash'], 'protocol_version': run['protocol_version']})
    return evidence


def writable_target(conn, variant_id, selection, data, *, lock=False):
    reviewer_id = shared_reviewer(conn, selection)
    if not has_decision_schema(conn):
        raise ValueError('독립 평가 DB를 먼저 초기화해주세요.')
    if lock:
        lock_asset(conn, variant_id)
    target = decision_target(conn, variant_id, data.round_id, reviewer_id, lock=lock)
    if not target:
        raise ReviewUnavailable
    if not target['latest_round'] or not target['closed_at'] or target['publication_held']:
        raise ValueError('현재 회차가 마감되고 공개된 뒤에만 팀 결론을 기록할 수 있습니다.')
    if target['judgment_id']:
        raise ValueError('팀 결론이 이미 확정됐습니다. 최신 결론을 확인해주세요.')
    if not target['review_ids'] or target['frozen_at'] != data.publication_at:
        raise ValueError('공개할 수 있는 의견이 변경됐습니다. 공동 검토를 다시 열어주세요.')
    return reviewer_id, target


def record_team_review(settings, variant_id, selection, data):
    # Hash outside the write transaction. An operator can hold or replace a
    # round during a slow check; the write then sees the latest state.
    with settings.connect() as conn:
        conn.autocommit = True
        with conn.transaction():
            _, target = writable_target(conn, variant_id, selection, data)
        evidence = decision_evidence(target, data)
        check_frozen_run_metadata(conn, variant_id, target)
        checked = verify_frozen_artifacts(conn, settings.state/'objects', target['runs'])
        with conn.transaction():
            reviewer_id, current = writable_target(conn, variant_id, selection, data, lock=True)
            if frozen_evidence(current) != frozen_evidence(target) or current['review_ids'] != target['review_ids']:
                raise ValueError('공개할 수 있는 의견이 변경됐습니다. 공동 검토를 다시 열어주세요.')
            check_frozen_run_metadata(conn, variant_id, current)
            recheck_verified_artifacts(conn, checked)
            return write_team_review(conn, variant_id, selection, reviewer_id, current, data, evidence)


def write_team_review(conn, variant_id, selection, reviewer_id, target, data, evidence):
    published_ids = target['review_ids']
    distinct = conn.execute("""SELECT count(DISTINCT reviewer_id) AS reviewers FROM personal_asset_reviews
        WHERE round_id=%s AND variant_id=%s AND review_id=ANY(%s)""",
        (data.round_id, variant_id, published_ids)).fetchone()['reviewers']
    if distinct < 2 or distinct != len(published_ids):
        raise ValueError('공개할 수 있는 의견이 변경됐습니다. 공동 검토를 다시 열어주세요.')
    previous_id = latest_asset_judgment_id(conn, variant_id)
    if previous_id != data.latest_judgment_id:
        raise ValueError('에셋 판정이 이미 변경됐습니다. 최신 내용을 다시 읽고 수정해주세요.')
    latest_discussion = conn.execute("""SELECT discussion_id FROM asset_review_discussions
        WHERE round_id=%s AND variant_id=%s ORDER BY recorded_at DESC,discussion_id DESC LIMIT 1""",
        (data.round_id, variant_id)).fetchone()
    if (latest_discussion['discussion_id'] if latest_discussion else None) != data.latest_discussion_id:
        raise ValueError('논의 이력이 변경됐습니다. 공동 검토를 다시 열어주세요.')

    recorder = selection.check(conn, touch=True)['name']
    if data.action == 'continue':
        discussion_id = uuid4()
        conn.execute("""INSERT INTO asset_review_discussions
            (discussion_id,round_id,variant_id,recorder_id,recorder_name,note) VALUES (%s,%s,%s,%s,%s,%s)""",
            (discussion_id, data.round_id, variant_id, reviewer_id, recorder, data.reason))
        return {'discussion_id': discussion_id}
    followup = None
    if data.followup_reviewer_id:
        owner = conn.execute("""SELECT r.name FROM asset_review_assignments a JOIN reviewers r USING(reviewer_id)
            WHERE a.round_id=%s AND a.variant_id=%s AND a.reviewer_id=%s AND r.active""",
            (data.round_id, variant_id, data.followup_reviewer_id)).fetchone()
        if not owner:
            raise ValueError('다음 확인 담당은 활성 배정자 중에서 지정해주세요.')
        followup = {'check': data.followup_check, 'reviewer': owner['name'],
                    'date': data.followup_date.isoformat()}
    details = {'kind': 'team_decision', 'round_id': data.round_id, 'rubric_version': target['rubric_version'],
               'asset_hash': target['asset_hash'], 'source_namespace': target['source_namespace'],
               'publication_at': target['frozen_at'].isoformat(), 'memo': data.reason, 'evidence': evidence,
               'previous_judgment_id': str(previous_id) if previous_id else None, 'followup': followup}
    saved = insert_judgment(conn, 'asset_judgments', reviewer_id, variant_id=variant_id,
                            outcome=data.outcome, reviewer=recorder, details=Jsonb(details))
    conn.execute("""INSERT INTO asset_review_decisions
        (round_id,variant_id,judgment_id,previous_judgment_id,followup_reviewer_id) VALUES (%s,%s,%s,%s,%s)""",
        (data.round_id, variant_id, saved['judgment_id'], previous_id, data.followup_reviewer_id))
    return saved
