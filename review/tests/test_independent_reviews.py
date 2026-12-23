from concurrent.futures import ThreadPoolExecutor
import shutil
from uuid import uuid4

import pytest

from conftest import edit_csv, edit_meta
from simasset_review.artifacts import ArtifactIntegrityError, verify_frozen_artifacts
from simasset_review.db import import_bundle, initialize
from simasset_review.independent_reviews import RoundManifest, apply_round, close_round
from simasset_review.reviewers import configure
from test_remote_import import params, run_tar
from test_reviewer_session import A, B, ROSTER, TOKEN, client, choose

C = 'demo-c'


@pytest.fixture
def case(database, client, bundle, namespace):
    edit_meta(bundle/'meta.json', lambda data: data.update(fixture_case=namespace))
    record = import_bundle(database, bundle, namespace, 'fixture')
    assert record['status'] == 'imported', record
    run = client.get('/api/runs/'+record['run_id']).json()
    variant = '/api/variants/'+run['variant_id']
    path = variant+'/personal-review'
    manifest = {
        'schema_version': 1, 'round_id': namespace, 'source_namespace': namespace,
        'rubric_version': 'fixture-rubric',
        'targets': [{
            'variant_id': run['variant_id'], 'asset_hash': run['asset_version'],
            'run_ids': [run['run_id']], 'reviewers': [A,B],
        }],
    }
    return variant, path, run, manifest


def open_round(database, manifest):
    apply_round(database, RoundManifest.model_validate(manifest))


def submit(client, path, key, manifest, *, expected=201, **fields):
    response = client.post(path, headers=key, json={
        'round_id': manifest['round_id'], 'outcome': 'pass', **fields,
    })
    assert response.status_code == expected, response.text
    if expected == 201:
        assert response.headers['cache-control'] == 'no-store'
    return response.json()


def test_personal_observations_keep_explicit_scene_links_and_prior_revisions(database, client, case):
    variant, path, run, manifest = case
    configure(database, ROSTER)
    open_round(database, manifest)
    alice = choose(client)
    bob = choose(client, B, browser='2'*32)
    fixed = client.get(path, headers=alice).json()['assignment']['runs'][0]
    files = {file['filename']: file['artifact_id'] for file in fixed['artifacts']}
    point = {'reason':'gap_filled', 'run_id':fixed['run_id'], 'artifact_id':files['timeseries.csv'], 'seconds':0}
    second = {**point, 'reason':'not_settling', 'seconds':0.002}
    fields = {'reasons':['gap_filled','not_settling'], 'memo':'관찰 메모', 'reason_evidence':[point, second]}
    for links, status in (([{**point, 'run_id':str(uuid4())}], 409),
                          ([{**point, 'artifact_id':files['meta.json']}], 409),
                          ([{**point, 'reason':'axis_deviation'}], 422),
                          ([point, point], 422)):
        submit(client, path, alice, manifest, expected=status, **{**fields, 'reason_evidence':links})
    submit(client, path, alice, manifest, expected=422, reasons=['other_observation'], memo='  ')
    submit(client, path, alice, manifest, expected=409, reasons=['no_such_rubric'], memo='메모')
    stored = database.state/'objects'/run['bundle_sha256']/'timeseries.csv'
    original = stored.read_bytes()
    try:
        stored.write_bytes(original + b'changed')
        submit(client, path, alice, manifest, expected=409, **fields)
    finally:
        stored.write_bytes(original)
    previous = submit(client, path, alice, manifest, **fields)
    assert client.get(path, headers=bob).json()['assignment']['history'] == []
    revision = submit(client, path, alice, manifest, supersedes_review_id=previous['review_id'],
                      **{**fields, 'reason_evidence':[point, {**second, 'seconds':None}]})
    history = client.get(path, headers=alice).json()['assignment']['history']
    assert [entry['review_id'] for entry in history] == [revision['review_id'], previous['review_id']]
    assert history[0]['reason_evidence'] == [point, {**second, 'seconds':None}]
    assert history[1]['reason_evidence'] == [point, second]
    assert history[0]['outcome'] == 'pass' and history[0]['memo'] == '관찰 메모'
    submit(client, path, bob, manifest, reasons=['mass_only'])
    shared_path = variant+'/shared-review'
    params = {'round_id':manifest['round_id']}
    result = client.get(shared_path, params=params, headers=alice).json()
    assert 'opinions' not in result
    assert {scene['seconds']:scene['reasons'] for scene in result['scenes']} == {
        0:['gap_filled'], None:['not_settling'],
    }
    close_round(database, manifest['round_id'])
    opinions = client.get(shared_path, params=params, headers=alice).json()['opinions']
    assert next(opinion for opinion in opinions if opinion['reviewer_id']==A)['reason_evidence'] == history[0]['reason_evidence']
    assert next(opinion for opinion in opinions if opinion['reviewer_id']==B)['reason_evidence'] == []


def test_main_reason_order_and_the_rounds_own_rubric(database, client, case):
    variant, path, run, manifest = case
    configure(database, ROSTER)
    with database.connect() as conn:   # a round keeps its rubric after the file moves on
        conn.execute('''INSERT INTO review_rubrics(rubric_version,rubric_id,position,category,name,criterion,threshold,tests,outcome,rules)
            VALUES ('old-test','old_rule',1,'형상','옛 루브릭','옛 기준','없음','낙하','fail','{"test_types":["drop"],"checks":[]}')''')
    manifest = {**manifest, 'rubric_version': 'old-test'}
    open_round(database, manifest)
    alice = choose(client)
    offered = client.get(path, headers=alice).json()['assignment']['rubrics']
    assert offered == [{'rubric_id':'old_rule', 'category':'형상', 'name':'옛 루브릭', 'criterion':'옛 기준',
                        'outcome':'fail', 'test_types':['drop'], 'checks':[]}]
    submit(client, path, alice, manifest, expected=409, reasons=['not_settling'], memo='메모')
    condition = f"{run['test_type']}:{run['config']['condition']}"
    first = submit(client, path, alice, manifest, reasons=['old_rule', condition])
    # Changing only the main reason is a new revision.
    submit(client, path, alice, manifest, reasons=[condition, 'old_rule'], supersedes_review_id=first['review_id'])
    history = client.get(path, headers=alice).json()['assignment']['history']
    assert [entry['reasons'] for entry in history] == [[condition, 'old_rule'], ['old_rule', condition]]


def test_review_starts_off_and_active_round_only_exposes_my_reviews(database, client, case):
    variant, path, run, manifest = case
    assert client.get(path).json() == {'active':False, 'assignment':None}
    submit(client, path, None, manifest, expected=403)
    old = client.post(variant+'/judgments', json={'reviewer':'기존 시범', 'outcome':'pass'})
    assert old.status_code == 201

    with pytest.raises(ValueError, match='평가자 선택 명단'):
        open_round(database, manifest)
    configure(database, {**ROSTER, C:'시범 C'})
    open_round(database, manifest)
    initialize(database)
    alice = choose(client)
    bob = choose(client, B, browser='2'*32)
    third = client.post('/api/reviewer-session', headers={'X-Reviewer-Browser':'3'*32}, json={'reviewer_id':C})
    assert third.status_code == 200
    unassigned = {'X-Reviewer-Browser':'3'*32, TOKEN:third.json()['token']}
    for key in (None,unassigned):
        response = client.get(path, headers=key)
        assert response.json() == {'active':True,'assignment':None}
        assert response.headers['cache-control'] == 'no-store'
        assert client.get(path, headers=key, params={'round_id':manifest['round_id']}).status_code == 404
    submit(client, path, unassigned, manifest, expected=404)
    submit(client, path, unassigned, {**manifest,'round_id':'unknown-round'}, expected=404)
    submit(client, path, alice, manifest, reviewer=ROSTER[B], expected=422)
    submit(client, path, alice, manifest, reviewer_id=B, expected=422)
    submit(client, path, {**alice,'Origin':'https://example.org'}, manifest, expected=403)

    assigned = client.get(path, headers=alice).json()['assignment']
    assert assigned['history'] == []
    assert assigned['asset_hash'] == run['asset_version']
    assert assigned['rubric_version'] == manifest['rubric_version']
    [fixed] = assigned['runs']
    assert fixed['run_id'] == run['run_id'] and fixed['bundle_sha256'] == run['bundle_sha256']
    assert fixed['seed'] == run['seed']
    assert fixed['common_hash'] == run['config'].get('common_hash')
    assert not {'reviewer_id','reviewers','assigned_count','submission_count'} & assigned.keys()
    evidence = fixed['artifacts'][0]['artifact_id']
    first = submit(client, path, alice, manifest, memo='첫 기록 A', evidence_ids=[evidence])
    submit(client, path, alice, manifest, expected=409)
    submit(client, path, alice, manifest, expected=409,
           supersedes_review_id=first['review_id'], memo='첫 기록 A', evidence_ids=[evidence])
    after_a = client.get(path, headers=bob)
    assert after_a.json()['assignment']['history'] == []
    assert first['review_id'] not in after_a.text and '첫 기록 A' not in after_a.text
    submit(client, path, bob, manifest, supersedes_review_id=first['review_id'], expected=409)
    other = submit(client, path, bob, manifest, memo='개인 기록 B')
    revised = submit(client, path, alice, manifest, supersedes_review_id=first['review_id'],
                     outcome='fail', reasons=['stability'], memo='정정 A')
    a_history = client.get(path, headers=alice).json()['assignment']['history']
    assert [(h['review_id'],h['revision'],h['memo'],h['supersedes_review_id']) for h in a_history] == [
        (revised['review_id'],2,'정정 A',first['review_id']), (first['review_id'],1,'첫 기록 A',None)]
    assert a_history[1]['evidence_ids'] == [evidence]
    mine = client.get(path, headers=bob).json()['assignment']['history']
    assert [h['review_id'] for h in mine] == [other['review_id']]
    assert 'reviewer_id' not in mine[0]
    for owner in (alice,bob):
        blocked = client.post(variant+'/judgments', headers=owner, json={
            'reviewer':ROSTER[A if owner is alice else B], 'outcome':'pass',
            'latest_judgment_id':old.json()['judgment_id']})
        assert blocked.status_code == 409
    masked = client.get(variant).json()
    assert masked['summary']['judgments_hidden'] and masked['history'] == []
    assert client.get('/api/runs/'+run['run_id']).json()['asset_review'] == masked
    assert '첫 기록 A' not in client.get('/api/assets').text
    configure(database, None)
    assert client.post(variant+'/judgments', json={
        'reviewer':'기존 시범', 'outcome':'pass',
        'latest_judgment_id':old.json()['judgment_id'],
    }).status_code == 409
    assert client.get(variant).json() == masked
    with database.connect() as conn:
        row = conn.execute('SELECT judgment_id FROM asset_judgments WHERE variant_id=%s',
                           (run['variant_id'],)).fetchone()
    assert str(row['judgment_id']) == old.json()['judgment_id']


def test_fixed_scope_excludes_later_runs_other_assets_and_wrong_manifests(database, client, bundle, case, namespace):
    _, path, original, manifest = case
    configure(database, ROSTER)
    bad_target = {**manifest['targets'][0], 'asset_hash':'b'*64}
    with pytest.raises(ValueError, match='해시'):
        open_round(database, {**manifest, 'targets':[bad_target]})
    with pytest.raises(ValueError, match='실행 묶음'):
        open_round(database, {**manifest, 'source_namespace':'wrong-batch'})
    with pytest.raises(ValueError, match='활성 명단'):
        open_round(database, {**manifest, 'targets':[{**manifest['targets'][0], 'reviewers':['missing']}]})
    assert client.get(path).json() == {'active':False,'assignment':None}
    open_round(database, manifest)
    with pytest.raises(ValueError, match='진행 중인'):
        open_round(database, {**manifest,'round_id':'second-'+namespace})

    # Another seed of the same file arrives through the legacy remote importer.
    edit_meta(bundle/'meta.json', lambda data:data.update(run_id='later-seed', seed=1))
    edit_csv(bundle/'summary.csv', lambda rows:[row.update(run_id='later-seed', seed='1') for row in rows])
    later = client.post('/api/imports', params=params(namespace), content=run_tar(bundle)).json()
    assert later['status'] == 'imported', later
    sibling = client.get('/api/runs/'+later['run_id']).json()
    assert sibling['variant_id'] == original['variant_id']
    edit_meta(bundle/'meta.json', lambda data:data.update(run_id='other-hash'))
    edit_csv(bundle/'summary.csv', lambda rows:[row.update(run_id='other-hash', asset_sha256='b'*64) for row in rows])
    other = import_bundle(database, bundle, namespace, 'fixture')
    assert other['status'] == 'imported', other
    other_run = client.get('/api/runs/'+other['run_id']).json()
    assert other_run['variant_id'] != original['variant_id']
    key = choose(client)
    for run in (sibling,other_run):
        submit(client,path,key,manifest,expected=409,evidence_ids=[run['artifacts'][0]['artifact_id']])
    submit(client,'/api/variants/'+other_run['variant_id']+'/personal-review',key,manifest,expected=404)
    assert [r['run_id'] for r in client.get(path,headers=key).json()['assignment']['runs']] == [original['run_id']]
    with database.connect() as conn:
        conn.execute("UPDATE test_runs SET bundle_sha256=%s WHERE run_id=%s", ('c'*64,original['run_id']))
    submit(client, path, key, manifest, expected=409)


def test_stale_tabs_round_close_and_parallel_first_submission(database, client, case, namespace):
    variant, path, _, manifest = case
    configure(database, ROSTER)
    open_round(database, manifest)
    first = choose(client)
    second = choose(client, browser='2'*32)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda key: client.post(path, headers=key, json={
            'round_id': manifest['round_id'], 'outcome':'pass'
        }), (first,second)))
    assert sorted(r.status_code for r in results) == [201,409]
    saved = next(r.json()['review_id'] for r in results if r.status_code == 201)
    choose(client,B,previous=first)
    submit(client,path,first,manifest,expected=403,supersedes_review_id=saved)
    with database.connect() as conn:
        conn.execute("UPDATE reviewer_sessions SET last_active_at=now()-interval '61 minutes'")
    submit(client,path,second,manifest,expected=403,supersedes_review_id=saved)
    second = choose(client,browser='2'*32)
    close_round(database, manifest['round_id'])
    assert client.get(path,headers=second).json()['assignment']['closed_at']
    submit(client,path,second,manifest,expected=409,supersedes_review_id=saved)
    historic = client.get(path,headers=second,params={'round_id':manifest['round_id']}).json()['assignment']
    assert historic['closed_at'] and historic['history'][0]['review_id'] == saved
    assert client.post(variant+'/judgments',headers=second,json={'reviewer':ROSTER[A],'outcome':'pass'}).status_code == 409
    with pytest.raises(ValueError, match='회차 ID'):
        open_round(database, manifest)
    again = {**manifest,'round_id':'next-'+namespace,'rubric_version':'fixture-rubric-next'}
    open_round(database, again)
    submit(client,path,second,manifest,expected=409,supersedes_review_id=saved)
    submit(client,path,second,again,expected=409,supersedes_review_id=saved)
    assert submit(client,path,second,again)['revision'] == 1


@pytest.mark.parametrize('fault', ['missing', 'changed', 'outside', 'wrong_bundle'])
def test_personal_review_checks_selected_stored_bytes(database, client, case, tmp_path, fault):
    _, path, run, manifest = case
    configure(database, ROSTER)
    open_round(database, manifest)
    reviewer = choose(client)
    artifacts = {row['filename']: row['artifact_id'] for row in run['artifacts']}
    selected = artifacts['timeseries.csv']
    other = artifacts['summary.csv']
    media = '/api/artifacts/' + selected
    objects = database.state/'objects'
    stored = objects/run['bundle_sha256']/'timeseries.csv'
    contents = stored.read_bytes()
    assert client.get(media).content == contents
    frozen = client.get(path, headers=reviewer).json()['assignment']['runs']
    with database.connect() as conn:
        verify_frozen_artifacts(conn, objects, frozen)

    if fault == 'missing':
        stored.rename(tmp_path/'moved.csv')
    elif fault == 'changed':
        stored.write_bytes(bytes([contents[0] ^ 1]) + contents[1:])
    elif fault == 'outside':
        moved = tmp_path/'outside.csv'
        stored.rename(moved)
        stored.symlink_to(moved)
    else:
        wrong_bundle = objects/'other-bundle'/run['bundle_sha256']/'timeseries.csv'
        wrong_bundle.parent.mkdir(parents=True)
        wrong_bundle.write_bytes(contents)
        with database.connect() as conn:
            conn.execute('UPDATE run_artifacts SET storage_uri=%s WHERE artifact_id=%s',
                         (str(wrong_bundle), selected))

    assert client.get(media).status_code == 409
    submit(client, path, reviewer, manifest, expected=409, evidence_ids=[selected])
    assert client.get(path, headers=reviewer).json()['assignment']['history'] == []
    with database.connect() as conn:
        assert conn.execute('SELECT count(*) AS n FROM personal_asset_reviews WHERE round_id=%s',
                            (manifest['round_id'],)).fetchone()['n'] == 0
        with pytest.raises(ArtifactIntegrityError):
            verify_frozen_artifacts(conn, objects, frozen)

    # Only checked evidence is read during a save. The reusable round check
    # can still find missing or changed files that the reviewer did not select.
    first = submit(client, path, reviewer, manifest, evidence_ids=[other])
    if stored.is_symlink():
        stored.unlink()
    stored.write_bytes(contents)
    with database.connect() as conn:
        conn.execute('UPDATE run_artifacts SET storage_uri=%s WHERE artifact_id=%s', (str(stored), selected))
        verify_frozen_artifacts(conn, objects, frozen)
    assert client.get(media).content == contents
    second = submit(client, path, reviewer, manifest, evidence_ids=[selected],
                    supersedes_review_id=first['review_id'])
    assert second['revision'] == 2


def test_one_round_can_pin_runs_from_several_batches(database, client, bundle, case, namespace, tmp_path):
    variant, path, run, manifest = case
    other = 'other-'+namespace
    second = tmp_path/'second'
    shutil.copytree(bundle, second)
    edit_meta(second/'meta.json', lambda data: data.update(fixture_case=other))
    record = import_bundle(database, second, other, 'fixture')
    assert record['status'] == 'imported', record
    run2 = client.get('/api/runs/'+record['run_id']).json()
    assert run2['variant_id'] != run['variant_id']
    configure(database, ROSTER)
    two = {**manifest, 'source_namespace':[namespace, other], 'targets':[
        manifest['targets'][0],
        {'variant_id':run2['variant_id'], 'asset_hash':run2['asset_version'], 'run_ids':[run2['run_id']], 'reviewers':[A,B]}]}
    with pytest.raises(ValueError, match='두 번'):
        RoundManifest.model_validate({**two, 'source_namespace':[namespace, namespace]})
    with pytest.raises(ValueError, match='실행 묶음'):   # a run outside the listed batches is refused
        open_round(database, {**two, 'source_namespace':[namespace, 'wrong-batch']})
    open_round(database, two)
    with database.connect() as conn:
        label = conn.execute('SELECT source_namespace FROM asset_review_rounds WHERE round_id=%s',
                             (manifest['round_id'],)).fetchone()['source_namespace']
    assert label == f'{namespace}, {other}'
    alice = choose(client)
    # Both files accept opinions; the pinned runs are checked against their own batch.
    submit(client, path, alice, manifest)
    submit(client, '/api/variants/'+run2['variant_id']+'/personal-review', alice, manifest)
    queue = client.get('/api/my-review-queue', headers=alice).json()
    assert queue
