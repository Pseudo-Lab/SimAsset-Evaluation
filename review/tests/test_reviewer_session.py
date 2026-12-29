"""Exercise the two existing judgment APIs through independent app instances."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from conftest import disposable_database, edit_meta
from simasset_review import db
from simasset_review.api import create_app
from simasset_review.db import import_bundle, initialize
from simasset_review.reviewers import configure, read_roster
from test_remote_import import params, run_tar

ROOT = '/api/reviewer-session'
BROWSER = 'X-Reviewer-Browser'
TOKEN = 'X-Reviewer-Session'
ROSTER = read_roster(Path(__file__).parents[1] / 'reviewers.example.json')
A, B = ROSTER
PASS = {'reviewer': ROSTER[A], 'outcome': 'pass'}


@pytest.fixture
def client(database):
    with TestClient(create_app(database)) as api:
        assert api.get(ROOT).json() == {'enabled': False}
        try:
            yield api
        finally:
            configure(database, None)


@pytest.fixture
def paths(database, bundle, namespace, client):
    # The pipeline integrity test deliberately corrupts the common snapshot.
    edit_meta(bundle/'meta.json',lambda m:m.update(fixture_case=namespace))
    result = import_bundle(database, bundle, namespace, 'fixture')
    assert result['status'] == 'imported', result
    run = result['run_id']
    variant = client.get('/api/runs/' + run).json()['variant_id']
    return f'/api/runs/{run}/judgments', f'/api/variants/{variant}/judgments'


def choose(client, key=A, browser='1'*32, previous=None):
    response = client.post(ROOT, json={'reviewer_id': key}, headers=previous or {BROWSER: browser})
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
    assert 'set-cookie' not in response.headers
    result = response.json()
    assert result['session']['name'] == ROSTER[key]
    assert 3590 < result['session']['expires_in'] <= 3600
    return {BROWSER: browser, TOKEN: result['token']}


def blocked(client, paths, headers, name=ROSTER[A]):
    for path in paths:
        result = client.post(path, headers=headers, json={**PASS, 'reviewer': name})
        assert result.status_code == 403


@pytest.mark.parametrize('rows', [
    [], {}, [{'reviewer_id': 'broken id', 'name': 'X'}], [{'reviewer_id': 'a', 'name': ' '}],
    [{'reviewer_id': 'a', 'name': 'x'*101}], [{'reviewer_id': 'a', 'name': 'x\x00y'}],
    [{'reviewer_id': 'a', 'name': 'A'}, {'reviewer_id': 'a', 'name': 'B'}],
    [{'reviewer_id': 'a', 'name': '시범'}, {'reviewer_id': 'b', 'name': '시범'}],
])
def test_invalid_roster_is_rejected(tmp_path, rows):
    path = tmp_path/'trial.json'
    path.write_text(json.dumps(rows))
    with pytest.raises(ValueError):
        read_roster(path)


def test_legacy_history_is_not_claimed_by_matching_name(database, client, paths):
    run, asset = paths
    old = [client.post(path, json=PASS).json()['judgment_id'] for path in paths]
    assert client.post(ROOT, headers={BROWSER:'1'*32}, json={'reviewer_id':A}).status_code == 403
    configure(database, ROSTER)
    initialize(database)
    initialize(database)
    key = choose(client)
    assert client.post(run, headers=key, json={**PASS,'supersedes_judgment_id':old[0]}).status_code == 409
    result = client.post(run, headers=key, json={**PASS, 'rationale':'새 기록'})
    assert result.status_code == 201
    assert client.post(asset, headers=key, json=PASS).status_code == 409
    assert client.post(asset, headers=key, json={**PASS,'latest_judgment_id':old[1]}).status_code == 201
    detail = client.get(run.removesuffix('/judgments')).json()
    for rows, original in zip((detail['judgments'],detail['asset_review']['history']), old):
        assert [j['reviewer_id'] for j in rows] == [A, None]
        assert rows[1]['judgment_id'] == original
    assert detail['asset_review']['summary']['reviewer_id'] == A
    assert detail['asset_review']['summary']['details']['run_judgment_ids'] == [result.json()['judgment_id']]
    configure(database, None)
    blocked(client, paths, key)
    assert client.post(run, json={**PASS,'reviewer':'자유 입력'}).status_code == 201


def test_switching_modes_preserves_separate_run_revision_chains(database, client, paths):
    run, _ = paths

    def write(previous=None, headers=None, expected=201):
        result = client.post(run, headers=headers, json={**PASS, 'supersedes_judgment_id': previous})
        assert result.status_code == expected
        if expected == 201:
            return result.json()['judgment_id']

    legacy = write()
    configure(database, ROSTER)
    key = choose(client)
    pilot = write(headers=key)
    configure(database, None)
    write(pilot, expected=409)
    legacy_revision = write(legacy)
    configure(database, ROSTER)
    key = choose(client)
    write(legacy_revision, headers=key, expected=409)
    pilot_revision = write(pilot, headers=key)
    history = client.get(run.removesuffix('/judgments')).json()['judgments']
    assert {row['judgment_id']: (row['reviewer_id'], row['current'], row['supersedes_judgment_id'])
            for row in history} == {
                legacy: (None, False, None),
                pilot: (A, False, None),
                legacy_revision: (None, True, legacy),
                pilot_revision: (A, True, pilot),
            }


def test_legacy_schema_upgrade_and_rollback_keep_asset_view_and_judgments(tmp_path, bundle, namespace):
    # Reconstruct the pre-pilot schema from the shared DDL so the test can run
    # from an exported checkout without git history.
    schema = Path(db.__file__).with_name('schema.sql').read_text(encoding='utf-8')
    before_pilot = schema.split('CREATE TABLE IF NOT EXISTS reviewer_settings', 1)[0]
    after_pilot = schema.split('CREATE TABLE IF NOT EXISTS import_attempts', 1)[1]
    legacy_schema = before_pilot + 'CREATE TABLE IF NOT EXISTS import_attempts' + after_pilot
    legacy_schema = legacy_schema.replace(""" AND NOT EXISTS (
  SELECT 1 FROM test_runs r JOIN test_cases c USING(case_id)
  JOIN asset_review_targets t USING(variant_id) WHERE r.run_id=j.run_id)""", '')
    start = legacy_schema.index('  WHERE NOT EXISTS (SELECT 1 FROM protected')
    end = legacy_schema.index('  ORDER BY j.variant_id', start)
    legacy_schema = legacy_schema[:start] + legacy_schema[end:]
    legacy_schema = legacy_schema.replace(' protected AS (SELECT DISTINCT variant_id FROM asset_review_targets),\n','')
    legacy_schema = legacy_schema.replace('\n LEFT JOIN protected hidden USING(variant_id);',';')
    for column in ('reviewed_runs','pass_runs','fail_runs','inconclusive_runs'):
        legacy_schema = legacy_schema.replace(f'CASE WHEN hidden.variant_id IS NULL THEN coalesce(runs.{column},0) END',
                                              f'coalesce(runs.{column},0)')
    # The dashboard views read tables that this older schema does not have.
    start = legacy_schema.index('-- One row per asset file for dashboard filters')
    legacy_schema = legacy_schema[:start] + legacy_schema[legacy_schema.index('-- Servers set up before these views', start):]
    asset_columns = {'variant_id','asset','asset_version','runs','reviewed_runs','pass_runs','fail_runs',
                     'inconclusive_runs','judgment_id','outcome','reviewer','details','reviewed_at'}

    with disposable_database(tmp_path) as settings:
        with settings.connect() as conn:
            conn.execute(legacy_schema)
        run_id = import_bundle(settings, bundle, namespace, 'fixture')['run_id']
        with TestClient(create_app(settings)) as legacy:
            assert legacy.get(ROOT).json() == {'enabled': False}
            run_path = '/api/runs/' + run_id
            variant = legacy.get(run_path).json()['variant_id']
            asset_path = '/api/variants/' + variant
            assert legacy.get(asset_path+'/personal-review').json() == {'active': False, 'assignment': None}
            run_post, asset_post = run_path+'/judgments', asset_path+'/judgments'
            legacy_run = legacy.post(run_post, json=PASS)
            assert legacy_run.status_code == 201
            legacy_run = legacy.post(run_post, json={**PASS,'supersedes_judgment_id':legacy_run.json()['judgment_id']})
            legacy_asset = legacy.post(asset_post, json=PASS)
            assert legacy_run.status_code == legacy_asset.status_code == 201
            assert legacy.get(asset_path).json()['summary']['reviewer_id'] is None
            assert 'reviewer_id' not in legacy.get(run_path).json()['judgments'][0]
            assert set(legacy.get('/api/assets').json()[0]) == asset_columns

        initialize(settings)
        configure(settings, ROSTER)
        with TestClient(create_app(settings)) as pilot:
            key = choose(pilot)
            pilot_run = pilot.post(run_post, headers=key, json=PASS)
            pilot_asset = pilot.post(asset_post, headers=key, json={
                **PASS, 'latest_judgment_id': legacy_asset.json()['judgment_id']})
            assert pilot_run.status_code == pilot_asset.status_code == 201
            assert pilot.get(asset_path).json()['summary']['reviewer_id'] == A
            assert pilot.get(run_path).json()['asset_review']['summary']['reviewer_id'] == A
            assert set(pilot.get('/api/assets').json()[0]) == asset_columns
            before_rollback = pilot.get(run_path).json()
        configure(settings, None)
        with settings.connect() as conn:
            conn.execute(legacy_schema)
        with TestClient(create_app(settings)) as restored:
            assert restored.get(run_path).json() == before_rollback
            assert set(restored.get('/api/assets').json()[0]) == asset_columns
            assert restored.post(run_post, json={
                **PASS, 'supersedes_judgment_id': legacy_run.json()['judgment_id']}).status_code == 201
        initialize(settings)


def test_session_is_required_for_both_paths_and_cross_site_changes_are_blocked(database, client, paths):
    configure(database, ROSTER)
    info = client.get(ROOT).json()
    assert info['session'] is None and [r['reviewer_id'] for r in info['reviewers']] == [A,B]
    assert client.post(ROOT, headers={BROWSER:'1'*32}, json={'reviewer_id':'missing'}).status_code == 403
    key = choose(client)
    for invalid in ({}, {BROWSER:'1'*32}, {**key, TOKEN:'fake'}, {**key, BROWSER:'2'*32}):
        blocked(client, paths, invalid)
    blocked(client, paths, key, ROSTER[B])
    other_site = {**key,'Origin':'https://example.org'}
    blocked(client, paths, other_site)
    assert client.post(ROOT, headers=other_site, json={'reviewer_id':B}).status_code == 403
    assert client.delete(ROOT, headers=other_site).status_code == 403
    assert client.post(ROOT+'/activity', headers=other_site).status_code == 403
    with TestClient(create_app(database)) as second:
        restored = second.get(ROOT, headers=key)
        assert restored.json()['session']['reviewer_id'] == A
        assert key[TOKEN] not in restored.text and restored.headers['cache-control'] == 'no-store'
        for path in paths:
            assert second.post(path, headers=key, json=PASS).status_code == 201


def test_switch_back_end_and_other_browser(database, client, paths):
    configure(database, ROSTER)
    first, same, separate = choose(client), choose(client), choose(client, browser='2'*32)
    assert first[TOKEN] != same[TOKEN]
    # A fresh tab has only a grouping ID and must explicitly select a name.
    assert client.get(ROOT, headers={BROWSER:first[BROWSER]}).json()['session'] is None
    second = choose(client, B)
    for old in first, same:
        blocked(client, paths, old)
        assert client.get(ROOT, headers=old).json()['session'] is None
        assert client.delete(ROOT, headers=old).status_code == 403
        assert client.post(ROOT, headers=old, json={'reviewer_id':A}).status_code == 403
    back = choose(client, A, previous=second)
    blocked(client, paths, first)
    blocked(client, paths, second, ROSTER[B])
    another_tab = choose(client)
    assert client.delete(ROOT, headers=back).status_code == 200
    for old in back, another_tab:
        blocked(client, paths, old)
    for path in paths:
        assert client.post(path, headers=separate, json=PASS).status_code == 201


def test_passive_reads_never_extend_idle_or_max_lifetime(database, client, paths):
    configure(database, ROSTER)
    key = choose(client)
    with database.connect() as conn:
        before = conn.execute("""UPDATE reviewer_sessions SET started_at=now()-interval '57 minutes',
            last_active_at=now()-interval '56 minutes' RETURNING last_active_at""").fetchone()
    assert 230 < client.get(ROOT, headers=key).json()['session']['expires_in'] <= 240
    for path in paths:
        assert client.get(path.removesuffix('/judgments'), headers=key).status_code == 200
    with database.connect() as conn:
        assert conn.execute('SELECT last_active_at FROM reviewer_sessions').fetchone() == before
    assert client.post(ROOT+'/activity', headers=key).json()['expires_in'] == 3600
    with database.connect() as conn:
        conn.execute("UPDATE reviewer_sessions SET started_at=now()-interval '477 minutes'")
    assert 170 < client.post(ROOT+'/activity', headers=key).json()['expires_in'] <= 180
    for column, age in [('started_at','8 hours'), ('last_active_at','60 minutes')]:
        key = choose(client)
        with database.connect() as conn:
            conn.execute(f'UPDATE reviewer_sessions SET {column}=clock_timestamp()-%s::interval', (age,))
        assert client.get(ROOT, headers=key).json()['session'] is None
        assert client.post(ROOT+'/activity', headers=key).status_code == 403
        blocked(client, paths, key)


def test_roster_change_is_atomic_and_import_does_not_require_selection(database, client, bundle, namespace):
    configure(database, ROSTER)
    key = choose(client)
    with pytest.raises(ValueError):
        configure(database, {'new-id': ROSTER[A]})
    assert client.get(ROOT, headers=key).json()['session']['reviewer_id'] == A
    configure(database, {B: ROSTER[B]})
    info = client.get(ROOT, headers=key).json()
    assert info['session'] is None and [r['reviewer_id'] for r in info['reviewers']] == [B]
    assert client.post(ROOT, headers={BROWSER:'1'*32}, json={'reviewer_id':A}).status_code == 403
    edit_meta(bundle/'meta.json',lambda m:m.update(fixture_case=namespace))
    response = client.post('/api/imports',params=params(namespace),content=run_tar(bundle))
    assert response.status_code == 200 and response.json()['status'] == 'imported'


def test_simultaneous_writers_and_revision_chains(database, client, paths):
    configure(database, ROSTER)
    keys = [choose(client), choose(client, browser='2'*32)]
    for path, previous in zip(paths, ['supersedes_judgment_id', 'latest_judgment_id']):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda key: client.post(path, headers=key, json=PASS), keys))
        assert sorted(r.status_code for r in results) == [201,409]
        first = next(r.json()['judgment_id'] for r in results if r.status_code==201)
        changed = {**PASS,previous:first,'outcome':'fail','reasons':['stability']}
        assert client.post(path, headers=keys[1], json=changed).status_code == 201
        assert client.post(path, headers=keys[0], json=changed).status_code == 409
    other = choose(client, B)
    detail = client.get(paths[0].removesuffix('/judgments')).json()
    for rows in detail['judgments'], detail['asset_review']['history']:
        assert [(r['outcome'],r['reviewer_id']) for r in rows] == [('fail',A),('pass',A)]
    attempted = {**PASS,'reviewer':ROSTER[B],'supersedes_judgment_id':detail['judgments'][0]['judgment_id']}
    assert client.post(paths[0], headers=other, json=attempted).status_code == 409
    assert client.post(paths[0], headers=other, json={**PASS,'reviewer':ROSTER[B]}).status_code == 201
    assert client.post(paths[1], headers=other, json={**PASS,'reviewer':ROSTER[B],
        'latest_judgment_id':detail['asset_review']['summary']['judgment_id']}).status_code == 201
    with database.connect() as conn:
        for table in ('run_judgments','asset_judgments'):
            row = conn.execute(f'SELECT reviewer FROM {table} WHERE reviewer_id=%s ORDER BY reviewed_at DESC LIMIT 1',(B,)).fetchone()
            assert row['reviewer'] == ROSTER[B]


def test_asset_scene_roundtrip_preserves_both_histories(client, database, bundle, namespace):
    from uuid import uuid4
    from test_video_fps import mp4

    edit_meta(bundle/'meta.json', lambda m: m.update(fixture_case=namespace))
    (bundle/'clip_visual.mp4').write_bytes(mp4(15360, 256, 150))
    run = import_bundle(database, bundle, namespace, 'fixture')['run_id']
    path = f'/api/runs/{run}'
    assert client.post(path+'/judgments', json=PASS).status_code == 201
    asset = '/api/variants/'+client.get(path).json()['variant_id']+'/judgments'
    old = client.post(asset, json=PASS)
    assert old.status_code == 201
    before = client.get(path).json()
    video = next(a for a in before['artifacts'] if a['filename'] == 'clip_visual.mp4')
    other = next(a for a in before['artifacts'] if a['artifact_type'] != 'video')
    payload = {**PASS, 'latest_judgment_id': old.json()['judgment_id']}
    scene = {'run_id': str(run), 'artifact_id': video['artifact_id'], 'seconds': 0.8}
    for invalid in ([scene, scene], [{**scene, 'run_id': str(uuid4())}],
                    [{**scene, 'artifact_id': other['artifact_id']}], [{**scene, 'seconds': 3}]):
        assert client.post(asset, json={**payload, 'scenes': invalid}).status_code == 409
    payload['scenes'] = [scene]
    assert client.post(asset, json=payload).status_code == 201
    assert client.post(asset, json=payload).status_code == 409
    after = client.get(path).json()
    history = after['asset_review']['history']
    assert after['judgments'] == before['judgments']
    assert history[1:] == before['asset_review']['history']
    assert history[0]['details']['scenes'] == [
        {**scene, 'filename': video['filename'], 'sha256': video['sha256']}]
