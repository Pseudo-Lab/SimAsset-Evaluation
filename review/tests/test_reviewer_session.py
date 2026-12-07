"""Exercise the two existing judgment APIs through independent app instances."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from conftest import edit_meta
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
