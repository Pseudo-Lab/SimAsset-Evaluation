from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest

from conftest import disposable_database
from simasset_review import independent_reviews, reviewers
from simasset_review.db import initialize
from simasset_review.independent_reviews import close_round
from simasset_review.reviewers import configure
from test_independent_reviews import case, open_round, submit
from test_reviewer_session import A, B, ROSTER, TOKEN, choose, client

C = 'demo-c'


@pytest.fixture
def database(tmp_path):
    with disposable_database(tmp_path/'visibility-state') as settings:
        initialize(settings)
        yield settings


def third_reviewer(client):
    headers = {'X-Reviewer-Browser':'3'*32}
    result = client.post('/api/reviewer-session', headers=headers, json={'reviewer_id':C})
    assert result.status_code == 200
    return {**headers,TOKEN:result.json()['token']}


@pytest.fixture
def round_with_three(database, client, case):
    variant, personal, run, manifest = case
    configure(database, {**ROSTER,C:'가상 C'})
    manifest['targets'][0]['reviewers'].append(C)
    open_round(database, manifest)
    return variant, personal, run, manifest, choose(client), choose(client,B,browser='2'*32), third_reviewer(client)


def publication(client, variant, manifest, key):
    result = client.get(variant+'/review-publication', headers=key, params={'round_id':manifest['round_id']})
    assert result.headers['cache-control']=='no-store'
    return result


def frozen_ids(database, manifest):
    with database.connect() as conn:
        row = conn.execute('SELECT review_ids FROM asset_review_publications WHERE round_id=%s',
                           (manifest['round_id'],)).fetchone()
    return {str(value) for value in row['review_ids']} if row else set()


def test_old_reads_filters_evidence_and_grafana_are_safe_after_close(database,client,case):
    variant, personal, run, manifest = case
    run_path = '/api/runs/'+run['run_id']
    secret = '발신자 표식'
    old_run = client.post(run_path+'/judgments', json={'reviewer':secret,'outcome':'fail','rationale':'실행 원문 표식'})
    old_asset = client.post(variant+'/judgments', json={'reviewer':secret,'outcome':'fail','memo':'대표 원문 표식'})
    assert old_run.status_code == old_asset.status_code == 201
    assert secret in client.get(run_path).text and secret in client.get(variant).text
    assert not client.get('/api/review-visibility').json()['protected_variants']
    configure(database, ROSTER)
    open_round(database, manifest)
    alice = choose(client)
    bob = choose(client,B,browser='2'*32)
    submit(client,personal,alice,manifest,memo='개인 원문 표식')
    assert client.get(personal,headers=bob).json()['assignment']['history']==[]
    assert client.get(personal).json() == {'active':True,'assignment':None}

    for closed in (False,True):
        if closed:
            close_round(database, manifest['round_id'])
            configure(database, None)
        assert run['variant_id'] in client.get('/api/review-visibility').json()['protected_variants']
        groups = client.get('/api/asset-index').json()['groups']
        assert [g['reviewed'] for g in groups if g['variant_id'] == run['variant_id']] == [None]
        for url in (run_path,variant,'/api/assets','/api/asset-index','/api/asset-index/search','/api/runs?variant_id='+run['variant_id'],'/api/runs?offset=0','/api/runs?asset='+run['asset']):
            response = client.get(url)
            assert response.status_code==200 and response.headers['cache-control']=='no-store'
            assert all(marker not in response.text for marker in (secret,'실행 원문 표식','대표 원문 표식',
                '개인 원문 표식',old_run.json()['judgment_id'],old_asset.json()['judgment_id']))
        assert client.get(run_path).json()['judgments']==[]
        assert client.get(variant).json()['history']==[]
        assert client.get(variant).json()['summary']['details'] is None
        assert client.get('/api/runs').json()[0]['judgments'] is None
        assert client.get(variant).json()['summary']['fail_runs'] is None
        assert client.get(run_path+'/series').json()['points']
        assert client.get('/api/artifacts/'+run['artifacts'][0]['artifact_id']).status_code==200
        key = {} if closed else alice
        name = ROSTER[A] if not closed else secret
        for path in (run_path,variant):
            assert client.post(path+'/judgments',headers=key,json={'reviewer':name,'outcome':'pass'}).status_code==409

    with database.connect() as conn:
        assert conn.execute('SELECT reviewer FROM run_judgments WHERE run_id=%s',(run['run_id'],)).fetchone()['reviewer']==secret
        assert conn.execute('SELECT reviewer FROM asset_judgments WHERE variant_id=%s',(run['variant_id'],)).fetchone()['reviewer']==secret
        conn.execute('CREATE ROLE test_sa04_grafana NOLOGIN')
        conn.execute('GRANT USAGE ON SCHEMA review TO test_sa04_grafana')
        conn.execute('GRANT SELECT ON v_current_judgments,v_asset_judgments TO test_sa04_grafana')
        conn.execute('SET LOCAL ROLE test_sa04_grafana')
        assert not conn.execute('SELECT * FROM v_current_judgments').fetchall()
        [masked] = conn.execute('SELECT * FROM v_asset_judgments').fetchall()
        assert masked['judgment_id'] is None and masked['details'] is None and masked['reviewed_runs'] is None
        assert not conn.execute("SELECT has_table_privilege(current_user,'asset_review_publications','SELECT') AS allowed").fetchone()['allowed']
        conn.rollback()


def test_automatic_publication_freezes_latest_and_blocks_when_evidence_changes(database,client,round_with_three):
    variant, personal, run, manifest, alice, bob, carol = round_with_three
    status = lambda: publication(client,variant,manifest,alice).json()
    assert status()=={'state':'waiting'}
    assert publication(client,variant,manifest,None).status_code==403
    one = submit(client,personal,alice,manifest,memo='secret a')
    last_a = submit(client,personal,alice,manifest,outcome='fail',reasons=['motion'],
                    supersedes_review_id=one['review_id'])
    last_b = submit(client,personal,bob,manifest,memo='secret b')
    assert status()=={'state':'waiting'}
    assert not frozen_ids(database,manifest)
    last_c = submit(client,personal,carol,manifest,outcome='inconclusive',reasons=['stability'])
    snapshot = {last_a['review_id'],last_b['review_id'],last_c['review_id']}
    assert frozen_ids(database,manifest)==snapshot
    result = {'state':'published','outcomes':{'pass':1,'fail':1,'inconclusive':1}}
    assert status()==result
    submit(client,personal,alice,manifest,outcome='pass',supersedes_review_id=last_a['review_id'])
    assert status()==result and frozen_ids(database,manifest)==snapshot

    # This file was never selected by anyone; the full comparison still needs it.
    stored = database.state/'objects'/run['bundle_sha256']/'timeseries.csv'
    contents = stored.read_bytes()
    stored.write_bytes(b'changed')
    assert status()=={'state':'evidence_required'}
    stored.write_bytes(contents)
    assert status()==result and frozen_ids(database,manifest)==snapshot
    close_round(database,manifest['round_id'],hold=True)
    assert status()=={'state':'waiting'} and frozen_ids(database,manifest)==snapshot


def test_summary_rechecks_session_after_evidence_read(client,round_with_three,monkeypatch):
    variant, personal, _, manifest, alice, bob, carol = round_with_three
    for key in (alice,bob,carol):
        submit(client,personal,key,manifest)
    original = independent_reviews.verify_frozen_artifacts
    def expire_after_verification(*args, **kwargs):
        original(*args, **kwargs)
        monkeypatch.setattr(reviewers,'MAX_AGE',timedelta(0))
    monkeypatch.setattr(independent_reviews,'verify_frozen_artifacts',expire_after_verification)
    response = publication(client,variant,manifest,alice)
    assert response.status_code==403 and 'outcomes' not in response.json()


@pytest.mark.parametrize('last_first',[True,False])
def test_last_submission_and_operator_close_are_serialized(database,client,round_with_three,monkeypatch,last_first):
    variant, personal, _, manifest, alice, bob, carol = round_with_three
    accepted = {submit(client,personal,alice,manifest)['review_id'],
                submit(client,personal,bob,manifest)['review_id']}
    original = independent_reviews.freeze_publication
    entered, proceed, trailing_started = Event(),Event(),Event()

    def controlled_freeze(conn,round_id,variant_id,*,allow_partial=False):
        if allow_partial != last_first:
            entered.set()
            assert proceed.wait(8)
        return original(conn,round_id,variant_id,allow_partial=allow_partial)

    monkeypatch.setattr(independent_reviews,'freeze_publication',controlled_freeze)
    def last_write():
        return client.post(personal,headers=carol,json={'round_id':manifest['round_id'],'outcome':'pass'})
    def close():
        close_round(database,manifest['round_id'])
    def run_second():
        trailing_started.set()
        return (close if last_first else last_write)()
    with ThreadPoolExecutor(max_workers=2) as pool:
        leading = pool.submit(last_write if last_first else close)
        assert entered.wait(8)
        trailing = pool.submit(run_second)
        assert trailing_started.wait(8)
        proceed.set()
        leading.result(timeout=8)
        trailing.result(timeout=8)
    result = (leading if last_first else trailing).result()
    if last_first:
        assert result.status_code==201
        accepted.add(result.json()['review_id'])
    else:
        assert result.status_code==409
        assert not client.get(personal,headers=carol,
                              params={'round_id':manifest['round_id']}).json()['assignment']['history']
    assert frozen_ids(database,manifest)==accepted
    assert publication(client,variant,manifest,alice).json()=={
        'state':'published','outcomes':{'pass':len(accepted),'fail':0,'inconclusive':0}}


def test_held_or_underfilled_round_has_no_results_and_new_round_does_not_mix(database,client,round_with_three):
    variant, personal, _, manifest, alice, bob, _ = round_with_three
    first = submit(client,personal,alice,manifest)
    close_round(database,manifest['round_id'])
    assert publication(client,variant,manifest,alice).json()=={'state':'waiting'}
    N = {**manifest,'round_id':'next-'+manifest['round_id']}
    open_round(database,N)
    submit(client,personal,alice,N,supersedes_review_id=first['review_id'],expected=409)
    submit(client,personal,alice,N)
    submit(client,personal,bob,N)
    close_round(database,N['round_id'],hold=True)
    assert publication(client,variant,N,alice).json()=={'state':'waiting'}
    assert not frozen_ids(database,N)
    submit(client,personal,bob,N,expected=409)
    assert client.get(personal,headers=alice,params={'round_id':manifest['round_id']}).json()['assignment']['history'][0]['review_id']==first['review_id']


def test_init_adopts_existing_open_submissions_and_holds_previously_closed_rounds(database,client,case,monkeypatch):
    variant, personal, _, closed = case
    configure(database,ROSTER)
    open_round(database,closed)
    alice = choose(client)
    bob = choose(client,B,browser='2'*32)
    opened = {**closed,'round_id':'next-'+closed['round_id']}
    with monkeypatch.context() as patch:
        # The previous release saved opinions without recording a publication.
        patch.setattr(independent_reviews,'freeze_publication',lambda *args, **kwargs: None)
        original = submit(client,personal,alice,closed)
        submit(client,personal,bob,closed)
        close_round(database,closed['round_id'])
        open_round(database,opened)
        now = {submit(client,personal,key,opened)['review_id'] for key in (alice,bob)}
    with database.connect() as conn:
        conn.execute('ALTER TABLE asset_review_rounds DROP COLUMN publication_held')
    initialize(database)
    initialize(database)
    assert frozen_ids(database,opened)==now
    assert not frozen_ids(database,closed)
    with database.connect() as conn:
        held = conn.execute('SELECT publication_held FROM asset_review_rounds WHERE round_id=%s',
                            (closed['round_id'],)).fetchone()
    assert held['publication_held']
    close_round(database,opened['round_id'])
    assert publication(client,variant,closed,alice).json()=={'state':'waiting'}
    assert publication(client,variant,opened,alice).json()['state']=='published'
    retained = client.get(personal,headers=alice,params={'round_id':closed['round_id']}).json()['assignment']
    assert retained['history'][0]['review_id']==original['review_id']
