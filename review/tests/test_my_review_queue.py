import pytest

from conftest import disposable_database, edit_csv, edit_meta
from simasset_review.db import import_bundle, initialize
from simasset_review.independent_reviews import close_round
from simasset_review.reviewers import configure
from test_independent_reviews import case, open_round, submit
from test_reviewer_session import A, B, ROSTER, TOKEN, choose, client

QUEUE = '/api/my-review-queue'
C = 'demo-c'


@pytest.fixture
def database(tmp_path):
    # Earlier tests intentionally leave rounds open in the shared test DB.
    with disposable_database(tmp_path/'queue-state') as settings:
        initialize(settings)
        yield settings


def load_queue(client, key):
    response = client.get(QUEUE, headers=key)
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'
    return response.json()


def files(rounds, round_id):
    return {file['variant_id']: file['submitted'] for round in rounds['rounds']
            if round['round_id'] == round_id for file in round['files']}


@pytest.fixture
def assignments(database, client, bundle, case, namespace):
    _, _, run, first = case

    def add_target(suffix, reviewers):
        marker = f'{namespace}-{suffix}'
        edit_meta(bundle/'meta.json', lambda data: data.update(run_id=marker))
        edit_csv(bundle/'summary.csv', lambda rows: [
            row.update(run_id=marker, asset_id=marker) for row in rows])
        result = import_bundle(database, bundle, namespace, 'fixture')
        assert result['status'] == 'imported', result
        detail = client.get('/api/runs/'+result['run_id']).json()
        return {'variant_id':detail['variant_id'],'asset_hash':detail['asset_version'],
                'run_ids':[detail['run_id']],'reviewers':reviewers}

    shared = first['targets'][0]
    official = client.post('/api/variants/'+shared['variant_id']+'/judgments', json={
        'reviewer':'기존 판정 시범', 'outcome':'inconclusive', 'memo':'official private marker',
    })
    assert official.status_code == 201
    first.update(targets=[shared,add_target('only-a',[A]),add_target('only-b',[B])])
    second = {**first,'round_id':'second-'+namespace,
              'targets':[add_target('second-round',[A])]}
    configure(database, {**ROSTER,C:'시범 C'})
    open_round(database, first)
    open_round(database, second)
    return first, second, run


def test_my_queue_reads_only_current_sessions_assignments_and_own_progress(database, client, assignments):
    first, second, run = assignments
    alice = choose(client)
    bob = choose(client,B,browser='2'*32)
    third = client.post('/api/reviewer-session', headers={'X-Reviewer-Browser':'3'*32}, json={'reviewer_id':C})
    assert third.status_code == 200
    empty = {'X-Reviewer-Browser':'3'*32,TOKEN:third.json()['token']}
    ids = [target['variant_id'] for target in first['targets']]
    other_round = second['targets'][0]['variant_id']

    initial = load_queue(client,alice)
    assert [row['round_id'] for row in initial['rounds']] == [second['round_id'],first['round_id']]
    assert files(initial,first['round_id']) == {ids[0]:False,ids[1]:False}
    assert files(initial,second['round_id']) == {other_round:False}
    assert files(load_queue(client,bob),first['round_id']) == {ids[0]:False,ids[2]:False}
    assert load_queue(client,empty) == {'rounds':[]}
    for record in initial['rounds']:
        assert set(record) == {'round_id','source_namespace','rubric_version','files'}
        for row in record['files']:
            assert set(row) == {'variant_id','asset','asset_hash','submitted'}

    # Round protection does not prevent legacy run judgments. They cannot
    # contribute to submission status or expose their author and outcome here.
    assert client.post('/api/runs/'+run['run_id']+'/judgments',headers=bob,
        json={'reviewer':ROSTER[B],'outcome':'fail','reasons':['motion'],'rationale':'legacy private marker'}).status_code == 201
    path = '/api/variants/'+ids[0]+'/personal-review'
    submit(client,path,bob,first,memo='bob private marker')
    assert load_queue(client,alice) == initial
    original = submit(client,path,alice,first,memo='alice first marker')
    submitted = load_queue(client,alice)
    assert files(submitted,first['round_id']) == {ids[0]:True,ids[1]:False}
    assert files(submitted,second['round_id']) == {other_round:False}
    submit(client,path,alice,first,memo='alice correction marker',outcome='inconclusive',
           supersedes_review_id=original['review_id'])
    assert load_queue(client,alice) == submitted
    close_round(database,first['round_id'])
    assert [row['round_id'] for row in load_queue(client,alice)['rounds']] == [second['round_id']]
    assert load_queue(client,bob)=={'rounds':[]}


def test_queue_requires_current_session_and_polling_does_not_extend_idle(database,client,assignments):
    assert client.get(QUEUE).status_code==403
    alice = choose(client)
    start = client.get('/api/reviewer-session',headers=alice).json()['session']['expires_in']
    for key in ({**alice,TOKEN:'invalid'}, {**alice,'X-Reviewer-Browser':'f'*32}):
        denied = client.get(QUEUE,headers=key)
        assert denied.status_code==403
        assert denied.headers['cache-control']=='no-store'
    with database.connect() as conn:
        before = conn.execute('SELECT last_active_at FROM reviewer_sessions').fetchone()
    load_queue(client,alice)
    with database.connect() as conn:
        assert conn.execute('SELECT last_active_at FROM reviewer_sessions').fetchone() == before
    assert client.get('/api/reviewer-session',headers=alice).json()['session']['expires_in'] <= start

    bob = choose(client,B,previous=alice)
    assert client.get(QUEUE,headers=alice).status_code==403
    assert load_queue(client,bob)['rounds']
    with database.connect() as conn:
        conn.execute("UPDATE reviewer_sessions SET last_active_at=now()-interval '61 minutes'")
    assert client.get(QUEUE,headers=bob).status_code==403
    configure(database,None)
    assert client.get(QUEUE,headers=bob).status_code==403
