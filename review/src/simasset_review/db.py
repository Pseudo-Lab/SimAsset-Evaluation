from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .artifacts import verified_artifact_path, video_fps, video_timing
from .bundle import STATUSES, InvalidBundle, derived_pose_replay, digest, uid, snapshot, parse, media_type
from .independent_reviews import backfill_publications, guard_legacy_judgments, has_decision_schema, lock_asset, protected_variant_ids
from .reviewers import Selection
from .rubrics import attach_rubrics, load_rubrics
from .run_context import check_batch_path, run_context


@dataclass
class Settings:
    state: Path
    dsn: str = field(repr=False)

    @classmethod
    def load(cls):
        state = Path(os.environ.get('SIMASSET_STATE_DIR', '.state')).resolve()
        config = json.loads((state/'config.json').read_text()) if (state/'config.json').exists() else {}
        dsn = os.environ.get('SIMASSET_DATABASE_URL', config.get('database_url', ''))
        if not dsn:
            raise RuntimeError('먼저 python scripts/local_db.py start를 실행해주세요.')
        conn = conninfo_to_dict(dsn)
        if conn.get('host') not in ('127.0.0.1', 'localhost', '::1'):
            raise RuntimeError('이 시제품은 로컬 개발 DB만 허용합니다.')
        if not conn.get('dbname', '').startswith('simasset_review'):
            raise RuntimeError('simasset_review 전용 DB를 사용해주세요.')
        return cls(state, dsn)

    def connect(self):
        return psycopg.connect(self.dsn, row_factory=dict_row, options='-c search_path=review,public')


def initialize(settings: Settings):
    with settings.connect() as conn:
        conn.execute(Path(__file__).with_name('schema.sql').read_text())
        backfill_publications(conn)
        load_rubrics(conn)


def attempt(conn, source, namespace, sha, run, status, details):
    conn.execute('''INSERT INTO import_attempts(attempt_id,source_path,source_namespace,
        bundle_sha256,run_id,status,diagnostics) VALUES(%s,%s,%s,%s,%s,%s,%s)''',
        (uuid4(), str(source), namespace, sha, run, status, Jsonb(details)))


def import_bundle(settings: Settings, source: Path, namespace: str, origin: str, label: str | None = None):
    if origin not in ('fixture', 'local_reproduction', 'team_shared') or not namespace.strip() or len(namespace)>128:
        raise ValueError('namespace와 origin을 명시해주세요.')
    sha = None
    # An uploaded run is read from a temporary folder; keep the sender's path in the record.
    recorded = label or source
    try:
        extra_source = None
        if label and label.startswith('upload:'):
            from .extra_transfer import upload_source
            extra_source = upload_source(source, label, namespace)
        path, sha, manifest = snapshot(source, settings.state/'objects')
        if extra_source:
            from .extra_bundle import parse_extra
            b = parse_extra(path, sha, manifest, extra_source)
        else:
            b = parse(path, sha, manifest)
        check_batch_path(b, recorded)
    except (InvalidBundle, OSError) as e:
        diagnostic = {'code': e.code if isinstance(e, InvalidBundle) else 'file_io', 'message': str(e)}
        with settings.connect() as conn:
            attempt(conn, recorded, namespace, sha, None, 'invalid', diagnostic)
        return {'status':'invalid', 'bundle_sha256':sha, **diagnostic}
    run = uid('run', namespace, b.source_id)
    with settings.connect() as conn:
        # Serialize the identity check and inserts across concurrent CLI processes.
        lock = int.from_bytes(run.bytes[:8], 'big', signed=True)
        conn.execute('SELECT pg_advisory_xact_lock(%s)', (lock,))
        old = conn.execute('SELECT * FROM test_runs WHERE source_namespace=%s AND source_run_id=%s',
                           (namespace, b.source_id)).fetchone()
        if old:
            same = old['bundle_sha256']==sha and old['origin']==origin
            status = 'duplicate' if same else 'conflict'
            message = '이미 저장한 동일 결과입니다.' if same else '동일 원본 ID의 내용 또는 출처 분류가 다릅니다. 기존 실행은 보존했습니다.'
            details = {'message':message, 'existing_bundle':old['bundle_sha256'], 'incoming_bundle':sha}
            attempt(conn, recorded, namespace, sha, old['run_id'], status, details)
            return {'status':status, 'run_id':str(old['run_id']), **details}
        asset = uid('asset', namespace, b.asset_id)
        variant = uid('variant', asset, b.asset_hash or 'unrecorded-bundle:'+sha)
        protocol = uid('protocol', b.test, b.profile)
        config_hash = digest(b.config)
        case = uid('case', variant, protocol, config_hash)
        conn.execute('INSERT INTO assets VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                     (asset, namespace, b.asset_id, b.asset_id))
        conn.execute('INSERT INTO asset_variants VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                     (variant, asset, b.asset_hash, Jsonb({}), Jsonb({'type':'unknown',
                      'hash_recorded': b.asset_hash is not None,
                      'note':'원본 에셋 해시는 출력 파일의 선언값입니다. 실제 적용 물성은 실행 config/raw_meta에 보존합니다.'})))
        conn.execute('INSERT INTO test_protocols VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                     (protocol, b.test, b.profile, Jsonb(b.metric_rules)))
        conn.execute('INSERT INTO test_cases VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                     (case, variant, protocol, config_hash, Jsonb(b.config)))
        conn.execute('''INSERT INTO test_runs(run_id,case_id,source_namespace,source_run_id,
          bundle_sha256,origin,seed,repeat_index,simulator,engine_version,harness_commit,
          execution_status,source_status,status_reason,raw_meta,source_manifest,warnings)
          VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
          (run,case,namespace,b.source_id,sha,origin,b.seed,b.repeat_index,b.simulator,b.engine_version,
           b.meta.get('git_commit') or None,STATUSES[b.status],b.status,b.meta.get('error'),
           Jsonb(b.meta),Jsonb(manifest),Jsonb(b.warnings)))
        for m in b.metrics:
            mid = uid('metric',protocol,m['name'],b.profile)
            conn.execute('INSERT INTO metric_definitions VALUES(%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING',
                         (mid,protocol,m['name'],m['unit'],b.profile))
            conn.execute('INSERT INTO run_metrics VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
                         (run,mid,m['value'],m['text'],m['valid'],m['reason'],m['raw_value'],m['raw_unit']))
        for f in manifest:
            kind,mime = media_type(f['path'])
            conn.execute('INSERT INTO run_artifacts VALUES(%s,%s,%s,%s,%s,%s,%s,%s)',
                         (uid('artifact',run,f['path']),run,kind,f['path'],str(path/f['path']),
                          f['sha256'],f['bytes'],mime))
        attempt(conn,recorded,namespace,sha,run,'imported',{'warnings':b.warnings})
    return {'status':'imported','run_id':str(run),'metrics':len(b.metrics),'warnings':b.warnings}


def list_runs(settings, asset='', test='', version='', origin='', offset=0, *, variant_id=None):
    with settings.connect() as conn:
        rows = conn.execute('''SELECT r.run_id,r.source_run_id,r.source_namespace,r.origin,r.seed,r.source_status,c.variant_id,
         r.execution_status,r.engine_version,r.imported_at,av.content_hash AS asset_version,
         r.simulator,r.repeat_index,
         CASE WHEN r.simulator='Isaac Sim' THEN r.raw_meta->>'mujoco_run_id' END AS mujoco_run_id,
         jsonb_build_object('variant',r.raw_meta->'variant','batch',r.raw_meta->'batch',
           'physics_dt',r.raw_meta->'physics_dt','timestep',r.raw_meta->'timestep',
           'kind',r.raw_meta->'kind',
           'video_status',r.raw_meta->'video_status','soft_diagnostics',r.raw_meta->'soft_diagnostics') AS timing,
         a.display_name AS asset,p.test_type,p.protocol_version,c.config->>'condition' AS condition,
         CASE WHEN p.test_type='joint' THEN jsonb_build_object(
             'joint',c.config->'joint','side',c.config->'side','start',c.config->'start',
             'goal',c.config->'goal','unit',c.config->'unit','motion',r.raw_meta->'joint_motion')
         END AS joint_target,
         nullif(lower(c.config->>'common_hash'), '') AS common_hash,
         (SELECT count(*) FROM v_current_judgments j WHERE j.run_id=r.run_id) AS judgments,
         (SELECT count(*) FROM run_artifacts ar WHERE ar.run_id=r.run_id AND ar.artifact_type='video') AS videos
         FROM test_runs r JOIN test_cases c USING(case_id) JOIN asset_variants av USING(variant_id)
         JOIN assets a USING(asset_id) JOIN test_protocols p USING(protocol_id)
         WHERE (%s='' OR a.display_name=%s) AND (%s='' OR p.test_type=%s)
          AND (%s='' OR av.content_hash=%s OR (%s='__missing__' AND av.content_hash IS NULL))
          AND (%s='' OR r.origin=%s) AND (%s::uuid IS NULL OR c.variant_id=%s)
         ORDER BY a.display_name,r.seed,r.imported_at,r.run_id LIMIT 1000 OFFSET %s''',
         (asset,asset,test,test,version,version,version,origin,origin,variant_id,variant_id,offset)).fetchall()
        protected = protected_variant_ids(conn, {row['variant_id'] for row in rows})
        for row in rows:
            if not row.get('joint_target'):
                row.pop('joint_target', None)
            row.update(run_context(row.pop('simulator'), row.pop('timing'), row.pop('repeat_index'),
                                   row.get('protocol_version', '')))
            if row['variant_id'] in protected:
                row.update(judgments=None, judgments_hidden=True)
        return rows


def asset_visibility(conn, variant_ids=None):
    """Map protected files to the team judgment currently allowed on public surfaces."""
    if not has_decision_schema(conn):
        return dict.fromkeys(protected_variant_ids(conn, variant_ids))
    if variant_ids is not None and not variant_ids:
        return {}
    scope = ' WHERE t.variant_id=ANY(%s)' if variant_ids is not None else ''
    rows = conn.execute("""WITH protected AS (
          SELECT t.variant_id, bool_or(r.closed_at IS NULL) AS open_round
          FROM asset_review_targets t JOIN asset_review_rounds r USING(round_id)
          """ + scope + """ GROUP BY t.variant_id)
        SELECT p.variant_id, current.judgment_id AS visible_judgment FROM protected p
        LEFT JOIN LATERAL (
          SELECT j.judgment_id FROM asset_review_decisions d JOIN asset_judgments j USING(judgment_id)
          WHERE d.variant_id=p.variant_id AND NOT p.open_round
          ORDER BY j.reviewed_at DESC,j.judgment_id DESC LIMIT 1
        ) current ON true""",
        (list(variant_ids),) if variant_ids is not None else ()).fetchall()
    return {row['variant_id']: row['visible_judgment'] for row in rows}


def list_assets(settings):
    """Each asset file that has runs, with its run counts and latest asset judgment."""
    with settings.connect() as conn:
        rows = conn.execute('''SELECT * FROM v_asset_judgments WHERE runs>0
          ORDER BY asset, asset_version''').fetchall()
        visibility = asset_visibility(conn, {row['variant_id'] for row in rows})
        for row in rows:
            if row['variant_id'] in visibility:
                row['independent_review'] = True
                if not row['judgment_id'] or visibility[row['variant_id']] != row['judgment_id']:
                    mask_asset_summary(row)
        return rows


def mask_asset_summary(summary):
    summary.update(judgment_id=None, outcome=None, reviewer=None, details=None, reviewed_at=None,
                   reviewed_runs=None, pass_runs=None, fail_runs=None, inconclusive_runs=None,
                   judgments_hidden=True)


def get_asset_review(settings, variant_id):
    with settings.connect() as conn:
        review = asset_review(conn, variant_id)
    return review if review['summary'] else None


def get_run(settings, run_id):
    with settings.connect() as conn:
        run = conn.execute('''SELECT r.*,a.display_name AS asset,av.content_hash AS asset_version,
          c.variant_id,c.config,p.test_type,p.protocol_version FROM test_runs r JOIN test_cases c USING(case_id)
          JOIN asset_variants av USING(variant_id) JOIN assets a USING(asset_id)
          JOIN test_protocols p USING(protocol_id) WHERE run_id=%s''',(run_id,)).fetchone()
        if not run: return None
        run.update(run_context(run['simulator'], run['raw_meta'], run['repeat_index'],
                               run.get('protocol_version', '')))
        run['derived_pose_replay'] = derived_pose_replay(run['source_manifest'])
        run['metrics'] = conn.execute('''SELECT d.metric_id,d.metric_name,d.unit,m.metric_value,m.metric_text,
          m.valid,m.invalid_reason,m.raw_value,m.raw_unit FROM run_metrics m
          JOIN metric_definitions d USING(metric_id) WHERE run_id=%s ORDER BY d.metric_name''',(run_id,)).fetchall()
        run['artifacts'] = conn.execute('''SELECT artifact_id,artifact_type,filename,sha256,size_bytes,mime_type,storage_uri
           FROM run_artifacts WHERE run_id=%s ORDER BY filename''',(run_id,)).fetchall()
        for item in run['artifacts']:
            storage_uri = item.pop('storage_uri')
            if item['mime_type'] == 'video/mp4':
                item['fps'] = video_fps(settings.state/'objects', storage_uri)
                item['derived_pose_replay'] = run['derived_pose_replay']
        run['asset_review'] = asset_review(conn, run['variant_id'])
        if (run['asset_review']['summary'] or {}).get('independent_review'):
            run.update(judgments=[], judgments_hidden=True)
        else:
            run['judgments'] = conn.execute('''SELECT j.*, NOT EXISTS(SELECT 1 FROM run_judgments n
              WHERE n.supersedes_judgment_id=j.judgment_id) AS current
              FROM run_judgments j WHERE run_id=%s ORDER BY reviewed_at DESC''',(run_id,)).fetchall()
        return run


def asset_review(conn, variant_id):
    """Latest asset judgment with run counts, plus every earlier asset judgment."""
    # Keep the shared view's columns compatible with older init-db scripts.
    # Reading the optional field via JSON also works on pre-pilot tables.
    summary = conn.execute('''SELECT v.*, to_jsonb(j)->>'reviewer_id' AS reviewer_id
      FROM v_asset_judgments v LEFT JOIN asset_judgments j USING(judgment_id)
      WHERE v.variant_id=%s''',(variant_id,)).fetchone()
    if not summary:
        return {'summary': None, 'history': []}
    visibility = asset_visibility(conn, [variant_id])
    if variant_id not in visibility:
        history = conn.execute("""SELECT * FROM asset_judgments WHERE variant_id=%s
            ORDER BY reviewed_at DESC, judgment_id""", (variant_id,)).fetchall()
        if variant_id not in asset_visibility(conn, [variant_id]):
            return {'summary': summary, 'history': history}

    summary['independent_review'] = True
    if not summary['judgment_id'] or visibility.get(variant_id) != summary['judgment_id']:
        mask_asset_summary(summary)
        summary['reviewer_id'] = None
        return {'summary': summary, 'history': []}

    # Publish only official team decisions and their shared discussion history.
    summary['reviewer_id'] = None
    history = conn.execute("""SELECT j.judgment_id,j.variant_id,j.outcome,j.reviewer,j.details,j.reviewed_at
        FROM asset_review_decisions d JOIN asset_judgments j USING(judgment_id)
        WHERE d.variant_id=%s ORDER BY j.reviewed_at DESC,j.judgment_id DESC""", (variant_id,)).fetchall()
    attach_rubrics(conn, history)
    discussions = conn.execute("""SELECT n.round_id,n.note,n.recorder_name,n.recorded_at
        FROM asset_review_discussions n JOIN asset_review_decisions d USING(round_id,variant_id)
        WHERE n.variant_id=%s AND NOT EXISTS (
            SELECT 1 FROM asset_review_targets t JOIN asset_review_rounds r USING(round_id)
            WHERE t.variant_id=n.variant_id AND r.closed_at IS NULL)
        ORDER BY n.recorded_at DESC,n.discussion_id DESC""", (variant_id,)).fetchall()
    if asset_visibility(conn, [variant_id]).get(variant_id) != summary['judgment_id']:
        mask_asset_summary(summary)
        summary['reviewer_id'] = None
        return {'summary': summary, 'history': []}
    return {'summary': summary, 'history': history, 'discussions': discussions}


def insert_judgment(conn, table, reviewer_id, **fields):
    # Leave the optional column out entirely on installations without the pilot schema.
    if reviewer_id is not None:
        fields['reviewer_id'] = reviewer_id
    fields['judgment_id'] = uuid4()
    conn.execute(sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(
        sql.Identifier(table), sql.SQL(',').join(map(sql.Identifier, fields)),
        sql.SQL(',').join(sql.Placeholder() for _ in fields)), tuple(fields.values()))
    return {'judgment_id': str(fields['judgment_id'])}


def add_judgment(settings, run_id, data, selection=Selection()):
    with settings.connect() as conn:
        reviewer_id = selection.authorize(conn, data['reviewer'])
        run = conn.execute('SELECT variant_id FROM test_runs JOIN test_cases USING(case_id) WHERE run_id=%s',
                           (run_id,)).fetchone()
        if not run:
            raise KeyError('실행이 없습니다.')
        lock_asset(conn, run['variant_id'])
        guard_legacy_judgments(conn, run['variant_id'])
        # One current chain for a reviewer/criterion/rubric. Concurrent stale writes conflict.
        identity = reviewer_id or data['reviewer']
        key = uid('judgment-lock',run_id,identity,data['criterion_key'],data['protocol_version'])
        conn.execute('SELECT pg_advisory_xact_lock(%s)',(int.from_bytes(key.bytes[:8],'big',signed=True),))
        if reviewer_id is not None:
            owner = sql.SQL('j.reviewer_id=%s')
        else:
            # The optional ID is NULL both for legacy rows and before init-db.
            owner = sql.SQL("j.reviewer=%s AND to_jsonb(j)->>'reviewer_id' IS NULL")
        current = conn.execute(sql.SQL('''SELECT judgment_id FROM run_judgments j WHERE run_id=%s
          AND NOT EXISTS (SELECT 1 FROM run_judgments n WHERE n.supersedes_judgment_id=j.judgment_id)
          AND {} AND criterion_key=%s AND protocol_version=%s ORDER BY reviewed_at DESC LIMIT 1''').format(owner),
          (run_id,identity,data['criterion_key'],data['protocol_version'])).fetchone()
        previous = data.get('supersedes_judgment_id')
        if (str(current['judgment_id']) if current else None) != (str(previous) if previous else None):
            raise ValueError('판정이 이미 변경됐습니다. 최신 내용을 다시 읽고 수정해주세요.')
        for evidence in data['evidence_ids']:
            valid = conn.execute('SELECT 1 FROM run_artifacts WHERE artifact_id=%s AND run_id=%s',
                                  (evidence,run_id)).fetchone()
            if not valid:
                raise ValueError('다른 실행의 근거 또는 존재하지 않는 근거입니다.')
        return insert_judgment(conn, 'run_judgments', reviewer_id, run_id=run_id,
            outcome=data['outcome'], reviewer=data['reviewer'], criterion_key=data['criterion_key'],
            protocol_version=data['protocol_version'], rationale=data['rationale'],
            evidence_ids=Jsonb([str(x) for x in data['evidence_ids']]),
            supersedes_judgment_id=previous, reasons=Jsonb(data.get('reasons',[])))


def latest_asset_judgment_id(conn, variant_id):
    row = conn.execute("""SELECT judgment_id FROM asset_judgments WHERE variant_id=%s
        ORDER BY reviewed_at DESC,judgment_id DESC LIMIT 1""", (variant_id,)).fetchone()
    return row['judgment_id'] if row else None


def asset_scenes(conn, objects, variant_id, points):
    """Resolve evidence only through this asset's runs and verified video files."""
    output, seen, videos = [], set(), {}
    for point in points:
        pair = (point['run_id'], point['artifact_id'])
        seconds = point['seconds']
        key = (*pair, seconds)
        if key in seen:
            raise ValueError('이미 첨부한 장면입니다.')
        seen.add(key)
        if pair not in videos:
            file = conn.execute("""SELECT a.*, r.bundle_sha256 FROM run_artifacts a
                JOIN test_runs r USING(run_id) JOIN test_cases c USING(case_id)
                WHERE c.variant_id=%s AND a.run_id=%s AND a.artifact_id=%s
                AND a.artifact_type='video' AND a.mime_type='video/mp4'""",
                (variant_id, *pair)).fetchone()
            if not file:
                raise ValueError('이 에셋의 실행에 속한 영상을 선택해주세요.')
            path = verified_artifact_path(objects, file, cached=True)
            timing = video_timing(objects, path)
            if not timing or timing[1] <= 0:
                raise ValueError('영상 길이를 확인할 수 없습니다.')
            videos[pair] = (file, timing[0] / timing[1])
        file, duration = videos[pair]
        if not 0 <= seconds <= duration + 0.0005:  # Player rounds to milliseconds.
            raise ValueError('영상 범위를 벗어난 시점입니다.')
        output.append({'run_id': str(pair[0]), 'artifact_id': str(pair[1]), 'seconds': seconds,
                       'filename': file['filename'], 'sha256': file['sha256']})
    return output


def add_asset_judgment(settings, variant_id, data, selection=Selection()):
    """Add the asset file's new latest judgment. Earlier rows stay as history."""
    with settings.connect() as conn:
        reviewer_id = selection.authorize(conn, data['reviewer'])
        if not conn.execute('SELECT 1 FROM asset_variants WHERE variant_id=%s',(variant_id,)).fetchone():
            raise KeyError('에셋이 없습니다.')
        lock_asset(conn, variant_id)
        guard_legacy_judgments(conn, variant_id)
        latest = latest_asset_judgment_id(conn, variant_id)
        seen = data.get('latest_judgment_id')
        if (str(latest) if latest else None) != (str(seen) if seen else None):
            raise ValueError('에셋 판정이 이미 변경됐습니다. 최신 내용을 다시 읽고 수정해주세요.')
        # Record which run judgments (latest per run) and protocol hashes the reviewer saw.
        runs = conn.execute('''SELECT DISTINCT ON (j.run_id) j.judgment_id FROM run_judgments j
          JOIN test_runs r USING(run_id) JOIN test_cases c USING(case_id) WHERE c.variant_id=%s
          AND NOT EXISTS (SELECT 1 FROM run_judgments n WHERE n.supersedes_judgment_id=j.judgment_id)
          ORDER BY j.run_id, j.reviewed_at DESC, j.judgment_id''',(variant_id,)).fetchall()
        hashes = conn.execute('''SELECT DISTINCT lower(config->>'common_hash') AS h FROM test_cases
          WHERE variant_id=%s AND nullif(config->>'common_hash','') IS NOT NULL ORDER BY 1''',
          (variant_id,)).fetchall()
        details = {'reasons':data.get('reasons',[]),'memo':data.get('memo',''),
                   'run_judgment_ids':[str(x['judgment_id']) for x in runs],
                   'common_hashes':[x['h'] for x in hashes]}
        if data.get('scenes'):
            details['scenes'] = asset_scenes(conn, settings.state/'objects', variant_id, data['scenes'])
        return insert_judgment(conn, 'asset_judgments', reviewer_id, variant_id=variant_id,
            outcome=data['outcome'], reviewer=data['reviewer'], details=Jsonb(details))
