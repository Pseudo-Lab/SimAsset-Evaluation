"""Operator page: the same roster and round rules as the CLI, through the shared login."""
from conftest import edit_meta
from simasset_review.db import import_bundle
from test_reviewer_session import A, B, ROSTER, client  # noqa: F401  (fixture)


def test_ops_page_applies_roster_opens_checks_and_closes_a_round(database, client, bundle, namespace):
    edit_meta(bundle/'meta.json', lambda data: data.update(fixture_case=namespace))
    record = import_bundle(database, bundle, namespace, 'fixture')
    run = client.get('/api/runs/'+record['run_id']).json()

    page = client.get('/ops')
    assert page.status_code == 200 and page.headers['cache-control'] == 'no-store'
    assert '/static/v-' in page.text and 'ops.js' in page.text

    state = client.get('/api/ops')
    assert state.headers['cache-control'] == 'no-store'
    assert state.json()['ready'] is True and state.json()['enabled'] is False
    assert namespace in [n['namespace'] for n in state.json()['namespaces']]

    roster = [{'reviewer_id': A, 'name': ROSTER[A]}, {'reviewer_id': B, 'name': ROSTER[B]}]
    # Roster rules are the roster-file rules.
    bad = client.put('/api/ops/reviewers', json={'enabled': True, 'reviewers': [{'reviewer_id': 'Bad', 'name': 'x'}]})
    assert bad.status_code == 409
    assert client.put('/api/ops/reviewers', json={'enabled': True, 'reviewers': []}).status_code == 409
    on = client.put('/api/ops/reviewers', json={'enabled': True, 'reviewers': roster})
    assert on.status_code == 200 and on.json()['enabled'] is True
    assert [r['reviewer_id'] for r in on.json()['reviewers'] if r['active']] == [A, B]

    targets = client.get('/api/ops/candidates', params={'namespace': namespace}).json()
    assert [t['variant_id'] for t in targets] == [run['variant_id']]
    assert targets[0]['namespace'] == namespace
    both = client.get('/api/ops/candidates', params=[('namespace', namespace), ('namespace', 'missing-batch')])
    assert [t['variant_id'] for t in both.json()] == [run['variant_id']]
    assert client.get('/api/ops/candidates').status_code == 422
    manifest = {'schema_version': 1, 'round_id': namespace, 'source_namespace': namespace, 'rubric_version': 'ops-test',
                'targets': [{'variant_id': run['variant_id'], 'asset_hash': run['asset_version'],
                             'run_ids': [run['run_id']], 'reviewers': [A, B], 'recorder_id': A}]}
    assert client.post('/api/ops/rounds', params={'check': 'true'}, json={**manifest, 'round_id': 'Bad'}).status_code == 422
    checked = client.post('/api/ops/rounds', params={'check': 'true'}, json=manifest)
    assert checked.status_code == 200 and checked.json()['checked'] is True
    assert namespace not in [r['round_id'] for r in client.get('/api/ops').json()['rounds']]  # a check writes nothing
    opened = client.post('/api/ops/rounds', json=manifest)
    assert opened.status_code == 200
    assert client.post('/api/ops/rounds', json=manifest).status_code == 409   # same round ID again

    row = next(r for r in client.get('/api/ops').json()['rounds'] if r['round_id'] == namespace)
    assert (row['targets'], row['assignments'], row['submitted'], row['closed_at']) == (1, 2, 0, None)
    assert row['reviewers'] == [{'reviewer_id': A, 'assigned': 1, 'submitted': 0},
                                {'reviewer_id': B, 'assigned': 1, 'submitted': 0}]

    closed = client.post(f'/api/ops/rounds/{namespace}/close')
    assert closed.status_code == 200
    assert next(r for r in closed.json()['rounds'] if r['round_id'] == namespace)['closed_at']
    assert client.post(f'/api/ops/rounds/{namespace}/close').status_code == 409
    reopened = client.post(f'/api/ops/rounds/{namespace}/reopen')
    assert reopened.status_code == 200
    assert next(r for r in reopened.json()['rounds'] if r['round_id'] == namespace)['closed_at'] is None
    assert client.post(f'/api/ops/rounds/{namespace}/reopen').status_code == 409
    assert client.post(f'/api/ops/rounds/{namespace}/close').status_code == 200
    held = client.post(f'/api/ops/rounds/{namespace}/hold').json()
    assert next(r for r in held['rounds'] if r['round_id'] == namespace)['publication_held'] is True
    assert client.post(f'/api/ops/rounds/{namespace}/reopen').status_code == 409   # held
    assert client.post(f'/api/ops/rounds/{namespace}/delete').status_code == 422
    assert client.post(f'/api/ops/rounds/{namespace}/hold', headers={'Origin': 'https://example.org'}).status_code == 403

    off = client.put('/api/ops/reviewers', json={'enabled': False})
    assert off.status_code == 200 and off.json()['enabled'] is False
