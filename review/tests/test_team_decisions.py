from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
import pytest

from conftest import disposable_database
from simasset_review import decisions, independent_reviews
from simasset_review.api import create_app
from simasset_review.db import import_bundle, initialize
from simasset_review.independent_reviews import RoundManifest, apply_round, close_round, round_candidates
from simasset_review.reviewers import configure
from test_grafana import dashboard_queries
from test_independent_reviews import C, case, open_round, submit
from test_reviewer_session import A, B, PASS, ROSTER, choose, client
from test_shared_reviews import database, run_manifest, selected


def state(client, variant, manifest, key, expected=200):
    response = client.get(variant+'/team-decision', headers=key, params={'round_id': manifest['round_id']})
    assert response.status_code == expected, response.text
    assert response.headers['cache-control'] == 'no-store'
    return response.json()


def payload(manifest, ready, **overrides):
    return {
        'round_id': manifest['round_id'], 'action': 'confirm', 'outcome': 'pass',
        'publication_at': ready['publication_at'] or datetime.now(timezone.utc).isoformat(),
        'latest_judgment_id': ready['latest_judgment_id'],
        'latest_discussion_id': ready['discussions'][0]['discussion_id'] if ready['discussions'] else None,
        'reason': '동일 조건에서 팀이 근거를 확인했습니다.',
        'confirmed': True, **overrides,
    }


def save(client, variant, key, value, expected=201):
    response = client.post(variant+'/team-decision', headers=key, json=value)
    assert response.status_code == expected, response.text
    assert response.headers['cache-control'] == 'no-store'
    return response.json()


def recorder_manifest(manifest, **changes):
    return {**manifest, 'targets': [{**manifest['targets'][0], 'recorder_id': A}], **changes}


def frozen_asset(run):
    return next(item['artifact_id'] for item in run['artifacts'] if item['filename'] == 'timeseries.csv')


def dashboard_row(conn, run):
    return next(row for row in conn.execute(dashboard_queries()[5]).fetchall()
                if row['asset'] == run['asset'] and row['asset_version'] == run['asset_version'][:8])


def test_explicit_team_decision_and_re_review(database, client, case):
    variant, personal, run, initial = case
    legacy = client.post(variant+'/judgments', json={**PASS, 'memo': '과거 개별 판정'})
    assert legacy.status_code == 201
    legacy_id = legacy.json()['judgment_id']
    old_run = client.post('/api/runs/'+run['run_id']+'/judgments', json=PASS)
    assert old_run.status_code == 201
    assert client.get(variant).json()['summary']['judgment_id'] == legacy_id

    configure(database, {**ROSTER, C: '시험 제삼자'})
    alice, bob = choose(client), choose(client, B, browser='2'*32)
    manifest = recorder_manifest(initial)
    fixed = frozen_asset(run)
    approved = RoundManifest.model_validate(manifest)
    [available] = round_candidates(database, manifest['source_namespace'])
    assert available['variant_id'] == run['variant_id'] and available['runs'][0]['run_id'] == run['run_id']
    apply_round(database, approved, check_only=True)
    assert not client.get('/api/review-visibility').json()['protected_variants']
    open_round(database, manifest)
    assert not state(client, variant, manifest, alice)['can_record']
    state(client, variant, manifest, None, 403)
    third = client.post('/api/reviewer-session', headers={'X-Reviewer-Browser':'3'*32}, json={'reviewer_id':C})
    third_headers = {'X-Reviewer-Browser':'3'*32, 'X-Reviewer-Session':third.json()['token']}
    state(client, variant, manifest, third_headers, 404)

    submit(client, personal, alice, manifest, memo='가려질 개인 의견 A')
    submit(client, personal, bob, manifest, memo='가려질 개인 의견 B')
    assert client.get(variant+'/shared-review', headers=alice, params={'round_id':manifest['round_id']}).json()['status'] == 'agreement'
    assert client.get(variant).json()['summary']['judgment_id'] is None
    ready = state(client, variant, manifest, alice)
    assert not ready['can_record']
    save(client, variant, alice, payload(manifest, ready, evidence_ids=[fixed]), 409)
    close_round(database, manifest['round_id'])

    ready = state(client, variant, manifest, alice)
    assert ready['can_record'] and ready['recorder_name'] == ROSTER[A]
    assert ready['latest_judgment_id'] == legacy_id
    # Any assignee may record once the round is closed.
    peer = state(client, variant, manifest, bob)
    assert peer['can_record'] and {r['reviewer_id'] for r in peer['followup_reviewers']} == {A, B}
    value = payload(manifest, ready, evidence_ids=[fixed])
    save(client, variant, third_headers, value, 404)
    save(client, variant, {**alice, 'Origin':'https://example.invalid'}, value, 403)
    save(client, variant, alice, {**value, 'confirmed':False}, 422)
    saved_note = save(client, variant, alice, payload(manifest, ready, action='continue',
                       outcome=None, confirmed=False, reason=' \t공동 확인을 이어갑니다.\n'))
    assert client.get(variant).json()['summary']['judgment_id'] is None
    save(client, variant, alice, value, 409)
    ready = state(client, variant, manifest, alice)
    assert ready['discussions'][0]['discussion_id'] == saved_note['discussion_id']

    # An explicit decision may differ from the anonymous distribution.
    decided = save(client, variant, alice, payload(manifest, ready, outcome='fail', evidence_ids=[fixed],
                   reason=' \t동일 조건에서 팀이 근거를 확인했습니다.\n',
                   evidence_points=[{'artifact_id':fixed,'seconds':0.002}]))['judgment_id']
    save(client, variant, alice, payload(manifest, ready, evidence_ids=[fixed]), 409)
    visible = client.get(variant).json()
    assert visible['summary']['judgment_id'] == decided and visible['summary']['outcome'] == 'fail'
    assert [row['judgment_id'] for row in visible['history']] == [decided]
    assert visible['discussions'][0]['note'] == '공동 확인을 이어갑니다.'
    details = visible['summary']['details']
    assert details['memo'] == '동일 조건에서 팀이 근거를 확인했습니다.'
    assert details['previous_judgment_id'] == legacy_id and details['rubric_version'] == manifest['rubric_version']
    assert details['evidence'][0]['artifact_id'] == fixed and details['evidence'][0]['seconds'] == 0.002
    assert details['evidence'][0]['bundle_sha256'] == run['bundle_sha256']
    assert '가려질 개인 의견' not in str(visible) and '과거 개별 판정' not in str(visible)
    assert client.get('/api/runs/'+run['run_id']).json()['judgments'] == []
    assert client.get('/api/assets').json()[0]['judgment_id'] == decided
    assert client.get('/api/review-visibility').json()['visible_team_decisions'] == {run['variant_id']:decided}

    with database.connect() as conn:
        conn.execute('CREATE ROLE simasset_sa06_fixture_reader NOLOGIN')
        conn.execute('GRANT USAGE ON SCHEMA review TO simasset_sa06_fixture_reader')
        conn.execute('GRANT SELECT ON v_asset_judgments,v_current_judgments,v_asset_reviews,v_rubrics TO simasset_sa06_fixture_reader')
        try:
            with conn.transaction():
                conn.execute('SET LOCAL ROLE simasset_sa06_fixture_reader')
                row = dashboard_row(conn, run)
                assert (row['outcome'],row['decision_round'],row['reasons']) == ('fail',manifest['round_id'],details['memo'])
                for name in ('personal_asset_reviews','asset_review_discussions','asset_review_decisions'):
                    assert not conn.execute("SELECT has_table_privilege(current_user,%s,'SELECT') AS allowed",
                                            (name,)).fetchone()['allowed']
        finally:
            conn.execute('RESET ROLE')
            conn.execute('DROP OWNED BY simasset_sa06_fixture_reader')
            conn.execute('DROP ROLE simasset_sa06_fixture_reader')

    later = recorder_manifest(initial, round_id=manifest['round_id']+'-next', rubric_version='fixture-next-rubric')
    open_round(database, later)
    assert client.get(variant).json()['history'] == []
    state(client, variant, manifest, alice, 404)
    save(client, variant, alice, payload(manifest, ready, evidence_ids=[fixed]), 404)
    assert client.post(variant+'/judgments', headers=alice, json={**PASS, 'latest_judgment_id':decided}).status_code == 409
    assert client.post('/api/runs/'+run['run_id']+'/judgments', headers=alice, json=PASS).status_code == 409
    with database.connect() as conn:
        assert dashboard_row(conn, run)['outcome'] is None
        assert conn.execute('SELECT count(*) AS n FROM asset_judgments').fetchone()['n'] == 2

    configure(database, None)
    save(client, variant, alice, payload(later, ready, evidence_ids=[fixed]), 403)
    submit(client, personal, None, later, expected=403)
    assert not client.get('/api/review-visibility').json()['visible_team_decisions']
    assert client.post(variant+'/judgments', json=PASS).status_code == 409
    configure(database, ROSTER)
    alice, bob = choose(client), choose(client, B, browser='2'*32)
    submit(client, personal, alice, later)
    submit(client, personal, bob, later)
    close_round(database, later['round_id'])
    ready = state(client, variant, later, alice)
    assert ready['latest_judgment_id'] == decided
    hold = payload(later, ready, outcome='inconclusive', evidence_ids=[fixed])
    save(client, variant, alice, hold, 422)
    invalid_owner = {**hold, 'followup_check':' \t재현 여부\n', 'followup_reviewer_id':C, 'followup_date':'2027-01-01'}
    save(client, variant, alice, invalid_owner, 409)
    next_id = save(client, variant, alice, {**invalid_owner, 'followup_reviewer_id':B})['judgment_id']
    configure(database, None)
    initialize(database)
    initialize(database)
    visible = client.get(variant).json()
    assert [row['judgment_id'] for row in visible['history']] == [next_id,decided]
    assert visible['summary']['details']['previous_judgment_id'] == decided
    assert visible['summary']['details']['followup'] == {'check':'재현 여부', 'reviewer':ROSTER[B], 'date':'2027-01-01'}
    assert visible['discussions'][0]['note'] == '공동 확인을 이어갑니다.'
    with database.connect() as conn:
        assert conn.execute('SELECT count(*) AS n FROM personal_asset_reviews').fetchone()['n'] == 4
        assert conn.execute('SELECT followup_reviewer_id FROM asset_review_decisions WHERE judgment_id=%s',
                            (next_id,)).fetchone()['followup_reviewer_id'] == B


def test_invalid_evidence_hold_and_stale_context(database, client, case, selected):
    variant, personal, run, initial = case
    alice, bob, _ = selected
    manifest = recorder_manifest(initial)
    open_round(database, manifest)
    submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest)
    close_round(database, manifest['round_id'])
    ready = state(client, variant, manifest, alice)
    fixed = frozen_asset(run)
    value = payload(manifest, ready, evidence_ids=[fixed])
    save(client, variant, alice, {**value,'latest_judgment_id':str(uuid4())}, 409)
    save(client, variant, alice, {**value,'publication_at':'2025-01-01T00:00:00Z'}, 409)
    save(client, variant, alice, {**value,'evidence_ids':[str(uuid4())]}, 409)
    save(client, variant, alice, {**value,'evidence_points':[{'artifact_id':str(uuid4()),'seconds':1}]}, 409)
    save(client, variant, alice, {**value,'reviewer':ROSTER[B]}, 422)
    stored = database.state/'objects'/run['bundle_sha256']/'meta.json'
    original = stored.read_bytes()
    stored.write_bytes(b'changed even though not selected')
    save(client, variant, alice, value, 409)
    stored.write_bytes(original)
    close_round(database, manifest['round_id'], hold=True)
    save(client, variant, alice, value, 409)
    assert client.get(variant).json()['history'] == []


def test_one_team_record_under_concurrent_saves(database, client, case, selected):
    variant, personal, run, initial = case
    alice, bob, _ = selected
    second_tab = choose(client, browser='4'*32)
    manifest = recorder_manifest(initial)
    open_round(database, manifest)
    submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest)
    close_round(database, manifest['round_id'])
    value = payload(manifest, state(client, variant, manifest, alice), evidence_ids=[frozen_asset(run)])

    def record(key, outcome):
        return client.post(variant+'/team-decision', headers=key, json={**value,'outcome':outcome})

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(record, alice, 'pass')
        second = pool.submit(record, second_tab, 'fail')
        responses = [first.result(),second.result()]
    assert sorted(response.status_code for response in responses) == [201,409]
    [judgment] = client.get(variant).json()['history']
    assert judgment['judgment_id'] == next(r.json()['judgment_id'] for r in responses if r.status_code==201)
    assert state(client, variant, manifest, alice)['decision']['judgment_id'] == judgment['judgment_id']


def test_mixed_protocol_cannot_be_confirmed(database, client, selected, run_manifest, monkeypatch):
    variant, initial, runs = run_manifest([('v4.4','aaaaaaaa'),('v4.4','bbbbbbbb')])
    alice, bob, _ = selected
    manifest = recorder_manifest(initial)
    with monkeypatch.context() as previous:
        previous.setattr(independent_reviews,'check_common_protocol',lambda runs: None)
        open_round(database, manifest)
        for key in (alice,bob):
            submit(client, variant+'/personal-review', key, manifest)
        close_round(database, manifest['round_id'])
        ready = state(client, variant, manifest, alice)
        assert ready['can_record']
    value = payload(manifest, ready, evidence_ids=[frozen_asset(runs[0])])
    assert not state(client, variant, manifest, alice)['can_record']
    assert '공통규약' in save(client, variant, alice, value, 409)['detail']
    assert client.get(variant).json()['history'] == []


@pytest.mark.parametrize(('change','expected'), [
    ('hold',409),('re-review',404),('end',403),('file',409),
])
def test_decision_rechecks_after_verifying_files(database, client, case, selected, monkeypatch, change, expected):
    variant, personal, run, initial = case
    alice, bob, _ = selected
    manifest = recorder_manifest(initial)
    open_round(database, manifest)
    submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest)
    close_round(database, manifest['round_id'])
    value = payload(manifest, state(client, variant, manifest, alice), evidence_ids=[frozen_asset(run)])
    verify = decisions.verify_frozen_artifacts
    checked, proceed = Event(), Event()

    def pause_after_hash(*args, **kwargs):
        evidence = verify(*args, **kwargs)
        checked.set()
        assert proceed.wait(8)
        return evidence

    def intervene():
        if change == 'hold':
            close_round(database, manifest['round_id'], hold=True)
        elif change == 're-review':
            open_round(database, recorder_manifest(manifest, round_id=manifest['round_id']+'-new'))
        elif change == 'end':
            assert client.delete('/api/reviewer-session', headers=alice).status_code == 200
        else:
            (database.state/'objects'/run['bundle_sha256']/'meta.json').write_bytes(b'swapped after hashing')

    monkeypatch.setattr(decisions, 'verify_frozen_artifacts', pause_after_hash)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempt = pool.submit(save, client, variant, alice, value, expected)
        try:
            assert checked.wait(5)
            pool.submit(intervene).result(timeout=4)
        finally:
            proceed.set()
        attempt.result(timeout=6)
    assert client.get(variant).json()['history'] == []


def test_sa05_schema_upgrade_preserves_rounds_views_and_legacy_history(tmp_path, bundle, namespace):
    from simasset_review import db

    schema = Path(db.__file__).with_name('schema.sql').read_text()
    start = schema.index('-- A discussion entry')
    end = schema.index('CREATE TABLE IF NOT EXISTS import_attempts', start)
    old = (schema[:start] + schema[end:]).replace(
        'ALTER TABLE asset_review_targets ADD COLUMN IF NOT EXISTS recorder_id text REFERENCES reviewers;\n','')
    start = old.index('  WHERE NOT EXISTS (SELECT 1 FROM protected')
    end = old.index('  ORDER BY j.variant_id',start)
    old = old[:start] + (
        '  WHERE NOT EXISTS (SELECT 1 FROM asset_review_targets t WHERE t.variant_id=j.variant_id)\n'
    ) + old[end:]
    # The dashboard views read tables that this older schema does not have.
    start = old.index('-- One row per asset file for dashboard filters')
    old = old[:start] + old[old.index('-- Servers set up before these views', start):]
    with disposable_database(tmp_path) as settings:
        with settings.connect() as conn:
            conn.execute(old)
        run_id = import_bundle(settings,bundle,namespace,'fixture')['run_id']
        with TestClient(create_app(settings)) as api:
            assert api.get('/api/reviewer-session').json() == {'enabled':False}
            run = api.get('/api/runs/'+run_id).json()
            variant_id = UUID(run['variant_id'])
            variant = '/api/variants/'+run['variant_id']
            previous = api.post(variant+'/judgments',json=PASS)
            assert previous.status_code == 201
            configure(settings,ROSTER)
            with settings.connect() as conn:
                columns = tuple(conn.execute('SELECT * FROM v_asset_judgments LIMIT 0').description)
                conn.execute("""INSERT INTO asset_review_rounds(round_id,source_namespace,rubric_version)
                    VALUES (%s,%s,'old-rubric')""",(namespace,namespace))
                frozen = independent_reviews.frozen_runs(conn,variant_id,namespace,[UUID(run_id)])
                conn.execute('INSERT INTO asset_review_targets VALUES (%s,%s,%s,%s)',
                             (namespace,variant_id,run['asset_version'],Jsonb(frozen)))
                for reviewer in ROSTER:
                    conn.execute('INSERT INTO asset_review_assignments VALUES (%s,%s,%s)',(namespace,variant_id,reviewer))
            alice, bob = choose(api), choose(api,B,browser='2'*32)
            manifest = {'round_id':namespace}
            first = submit(api,variant+'/personal-review',alice,manifest)
            submit(api,variant+'/personal-review',bob,manifest)
            close_round(settings,namespace)
            assert state(api,variant,manifest,alice)=={'available':False}
            initialize(settings)
            initialize(settings)
            # Rounds without a recorder are now recordable by any assignee.
            assert state(api,variant,manifest,alice)['can_record']
            assert api.get(variant+'/personal-review',headers=alice).json()['assignment']['history'][0]['review_id']==first['review_id']
            with settings.connect() as conn:
                new_columns = tuple(conn.execute('SELECT * FROM v_asset_judgments LIMIT 0').description)
                assert [(c.name,c.type_code) for c in columns] == [(c.name,c.type_code) for c in new_columns]
                assert str(conn.execute('SELECT judgment_id FROM asset_judgments').fetchone()['judgment_id']) == previous.json()['judgment_id']
                conn.execute(old)
                conn.rollback()
            assert api.get(variant).json()['history']==[]


def test_superseded_round_cannot_record_even_after_newer_round_closes(database, client, case, selected):
    variant, personal, run, initial = case
    alice, bob, _ = selected
    manifest = recorder_manifest(initial)
    open_round(database, manifest)
    submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest)
    close_round(database, manifest['round_id'])
    value = payload(manifest, state(client, variant, manifest, alice), evidence_ids=[frozen_asset(run)])
    later = recorder_manifest(initial, round_id=manifest['round_id']+'-new')
    open_round(database, later)
    submit(client, personal, alice, later)
    close_round(database, later['round_id'])
    assert not state(client, variant, later, alice)['can_record']
    assert not state(client, variant, manifest, alice)['can_record']
    save(client, variant, alice, value, 409)


@pytest.mark.parametrize(('action', 'outcome', 'field'), [
    ('continue', None, 'reason'),
    ('confirm', 'pass', 'reason'),
    ('confirm', 'inconclusive', 'reason'),
    ('confirm', 'inconclusive', 'followup_check'),
], ids=['discussion-reason', 'decision-reason', 'deferral-reason', 'deferral-followup'])
@pytest.mark.parametrize('blank', ['', ' ', '\t', '\n', ' \t\r\n\u00a0\u3000'],
                         ids=['empty', 'space', 'tab', 'newline', 'mixed-whitespace'])
def test_team_record_rejects_blank_text_without_writing(database, client, case, selected, action, outcome, field, blank):
    variant, personal, run, initial = case
    alice, bob, _ = selected
    manifest = recorder_manifest(initial)
    open_round(database, manifest)
    submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest)
    close_round(database, manifest['round_id'])
    ready = state(client, variant, manifest, alice)
    assert ready['can_record']

    fields = {'action': action, 'outcome': outcome, 'confirmed': action == 'confirm'}
    if action == 'confirm':
        fields['evidence_ids'] = [frozen_asset(run)]
    if outcome == 'inconclusive':
        fields.update(followup_check='근거를 다시 확인합니다.', followup_reviewer_id=B, followup_date='2027-01-01')
    fields[field] = blank
    value = payload(manifest, ready, **fields)
    response = client.post(variant+'/team-decision', headers=alice, json=value)
    assert response.status_code == 422, response.text
    with database.connect() as conn:
        counts = conn.execute("""SELECT
            (SELECT count(*) FROM asset_judgments) AS judgments,
            (SELECT count(*) FROM asset_review_decisions) AS decisions,
            (SELECT count(*) FROM asset_review_discussions) AS discussions""").fetchone()
    assert counts == {'judgments': 0, 'decisions': 0, 'discussions': 0}


def test_pass_needs_no_key_evidence_and_queue_filters_decided(database, client, case, selected):
    variant, personal, run, initial = case
    alice, bob, _ = selected
    manifest = recorder_manifest(initial)
    open_round(database, manifest)
    submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest, outcome='inconclusive', reasons=['motion'])
    close_round(database, manifest['round_id'])
    ready = state(client, variant, manifest, bob)
    save(client, variant, bob, payload(manifest, ready, outcome='fail'), 422)   # fail still cites evidence
    save(client, variant, bob, payload(manifest, ready, outcome='inconclusive'), 422)

    def queue(**params):
        response = client.get('/api/shared-review-queue', headers=alice, params={'limit': 24, **params})
        assert response.status_code == 200, response.text
        return response.json()['files']

    [row] = queue()
    assert row['decided'] is False and row['decision_outcome'] is None
    assert row['outcomes'] == {'pass': 1, 'fail': 0, 'inconclusive': 1}
    assert queue(decision='undecided') == [row] and queue(decision='decided') == []
    saved = save(client, variant, bob, payload(manifest, ready))   # pass without key evidence
    assert client.get(variant).json()['summary']['judgment_id'] == saved['judgment_id']
    assert state(client, variant, manifest, alice)['decision']['details']['evidence'] == []
    [row] = queue(decision='decided')
    assert row['decided'] is True and queue(decision='undecided') == []
    assert row['decision_outcome'] == 'pass' and queue(decision='pass') == [row]
    assert queue(decision='fail') == [] and queue(decision='inconclusive') == []

    name = row['asset']
    assert queue(q=name[2:-2].upper()) == [row]
    assert queue(q='%') == [] and queue(q='no-such-asset') == []
    assert queue(decision='pass', q=name, sort='fail_ratio') == [row] and queue(decision='pass', q='no-such-asset') == []
    assert client.get('/api/shared-review-queue', headers=alice, params={'decision': 'some'}).status_code == 422

    close_round(database, manifest['round_id'], hold=True)   # a held round hides the outcome again
    [row] = queue(decision='decided')
    assert row['decided'] is True and row['decision_outcome'] is None and 'outcomes' not in row
    assert queue(decision='pass') == []
