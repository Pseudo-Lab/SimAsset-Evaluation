from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import os
from pathlib import Path
import shutil
from threading import Event

import pytest

from conftest import disposable_database, edit_csv, edit_meta
from simasset_review import artifacts, independent_reviews, reviewers
from simasset_review.db import import_bundle, initialize
from simasset_review.independent_reviews import close_round
from simasset_review.reviewers import configure
from test_independent_reviews import C, case, open_round, submit
from test_reviewer_session import A, B, BROWSER, ROSTER, TOKEN, choose, client


@pytest.fixture
def database(tmp_path):
    with disposable_database(tmp_path / 'shared-state') as settings:
        initialize(settings)
        yield settings


@pytest.fixture
def selected(database, client):
    configure(database, {**ROSTER, C: '가상 평가자 셋'})
    browser = '3'*32
    response = client.post('/api/reviewer-session', headers={BROWSER: browser}, json={'reviewer_id': C})
    assert response.status_code == 200
    return choose(client), choose(client, B, browser='2'*32), {BROWSER: browser, TOKEN: response.json()['token']}


def detail(client, variant, manifest, key=None, endpoint='shared-review'):
    response = client.get(variant + '/' + endpoint, headers=key,
                          params={'round_id': manifest['round_id']})
    assert response.headers['cache-control'] == 'no-store'
    return response


def queue(client, key=None, **params):
    response = client.get('/api/shared-review-queue', headers=key, params=params)
    assert response.headers['cache-control'] == 'no-store'
    return response


def test_timeseries_only_different_reasons_and_frozen_scene(database, client, selected):
    review = Path(__file__).resolve().parents[1]
    manifest = json.loads((review / 'review-round.example.json').read_text())
    imported = import_bundle(database, review / 'examples' / 'settle-v4', manifest['source_namespace'], 'fixture')
    assert imported['status'] == 'imported'
    run = client.get('/api/runs/' + imported['run_id']).json()
    variant = '/api/variants/' + run['variant_id']
    personal = variant + '/personal-review'
    alice, bob, nonmember = selected
    open_round(database, manifest)
    [timeseries] = [item for item in run['artifacts'] if item['filename'] == 'timeseries.csv']
    assert all(item['artifact_type'] != 'video' for item in run['artifacts'])
    ref = timeseries['artifact_id']
    point = {'artifact_id': ref, 'seconds': 0.002}

    assert queue(client).status_code == 403
    assert detail(client, variant, manifest).status_code == 403
    assert queue(client, nonmember).json() == {'available': False, 'has_more': False, 'files': []}
    assert detail(client, variant, manifest, nonmember).status_code == 404

    first = submit(client, personal, alice, manifest, reasons=['motion'], evidence_ids=[ref],
                   evidence_points=[point], memo='개인 메모 A')
    assert queue(client, bob).json()['files'][0]['status'] == 'evaluating'
    waiting = detail(client, variant, manifest, bob).json()
    assert waiting['status'] == 'evaluating' and not {'runs', 'outcomes', 'reasons'} & waiting.keys()
    assert detail(client, variant, manifest, bob, 'review-publication').json() == {'state': 'waiting'}

    second = submit(client, personal, bob, manifest, reasons=['stability'], evidence_ids=[ref],
                    evidence_points=[point], memo='개인 메모 B')
    response = detail(client, variant, manifest, alice)
    result = response.json()
    assert result['status'] == queue(client, bob).json()['files'][0]['status'] == 'different_reasons'
    assert result['outcomes'] == {'pass': 2, 'fail': 0, 'inconclusive': 0}
    assert result['reasons'] == [{'reason': 'motion', 'count': 1}, {'reason': 'stability', 'count': 1}]
    [fixed] = result['runs']
    [cited] = [item for item in fixed['artifacts'] if item['artifact_id'] == ref]
    assert fixed['run_id'] == run['run_id']
    assert cited['channel'] == 'asset'
    assert cited['references'] == [{'seconds': 0.002, 'reasons': ['motion', 'stability']}]
    series = client.get('/api/runs/' + fixed['run_id'] + '/series').json()['points']
    assert any(sample['t'] == point['seconds'] and sample['max_pen'] == 0.001 for sample in series)
    for private in [*ROSTER.keys(), *ROSTER.values(), '개인 메모', first['review_id'], second['review_id']]:
        assert private not in response.text
    assert 'reviewer' not in response.text and 'submitted_at' not in response.text

    submit(client, personal, alice, manifest, reasons=['motion'], evidence_ids=[ref],
           evidence_points=[{**point, 'seconds': 0.004}], memo='개인 메모 A',
           supersedes_review_id=first['review_id'])
    history = client.get(personal, headers=alice).json()['assignment']['history']
    assert [item['evidence_points'][0]['seconds'] for item in history] == [0.004, 0.002]
    close_round(database, manifest['round_id'])
    closed = detail(client, variant, manifest, alice).json()
    opinions = closed.pop('opinions')
    assert closed == result
    # After the close the frozen opinions (not later corrections) are shared with their authors.
    assert sorted((o['reviewer_id'], o['outcome'], o['reasons'], o['memo']) for o in opinions) == sorted([
        (A, 'pass', ['motion'], '개인 메모 A'), (B, 'pass', ['stability'], '개인 메모 B')])
    assert {o['reviewer_name'] for o in opinions} == {ROSTER[A], ROSTER[B]}
    summary = detail(client, variant, manifest, alice, 'review-publication').text
    assert '개인 메모' not in summary and ROSTER[A] not in summary
    assert queue(client, alice, limit=0).json()['available']
    assert queue(client, alice, limit=1).json()['files'][0]['status'] == 'different_reasons'
    assert not queue(client, alice, limit=1, offset=1).json()['files']
    open_round(database, {**manifest, 'round_id': manifest['round_id']+'-later'})
    assert detail(client, variant, manifest, alice).status_code == 404
    assert detail(client, variant, manifest, alice, 'review-publication').json() == {'state': 'waiting'}


@pytest.mark.parametrize(('entries', 'close', 'status'), [
    ([('pass', [])], True, 'awaiting_more'),
    ([('pass', []), ('pass', [])], True, 'agreement'),
    ([('fail', ['motion']), ('fail', ['motion']), ('fail', ['motion'])], False, 'agreement'),
    ([('inconclusive', ['motion']), ('inconclusive', ['stability']), ('inconclusive', ['motion'])], False, 'hold'),
    ([('inconclusive', []), ('pass', []), ('pass', [])], False, 'hold'),
    ([('pass', []), ('fail', ['motion']), ('inconclusive', ['stability'])], False, 'mixed'),
])
def test_status_priority_and_legacy_reasons(database, client, case, selected, entries, close, status):
    variant, personal, _, manifest = case
    manifest['targets'][0]['reviewers'].append(C)
    open_round(database, manifest)
    for key, (outcome, reasons) in zip(selected, entries):
        submit(client, personal, key, manifest, outcome=outcome, reasons=reasons, memo='개인 기록')
    if close:
        close_round(database, manifest['round_id'])
    result = detail(client, variant, manifest, selected[0]).json()
    assert result['status'] == status == queue(client, selected[0]).json()['files'][0]['status']
    if status == 'awaiting_more':
        assert 'outcomes' not in result
    else:
        assert result['outcomes']['inconclusive'] == sum(outcome == 'inconclusive' for outcome, _ in entries)
        assert result['without_structured_reason'] == sum(not reasons for _, reasons in entries)


def test_video_points_validation_and_list_verification_cache(database, client, bundle, namespace, selected, monkeypatch):
    (bundle / 'clip_visual.mp4').write_bytes(b'synthetic clip for import integrity')
    imported = import_bundle(database, bundle, namespace, 'fixture')
    assert imported['status'] == 'imported'
    run = client.get('/api/runs/' + imported['run_id']).json()
    variant = '/api/variants/' + run['variant_id']
    personal = variant + '/personal-review'
    manifest = {'schema_version': 1, 'round_id': namespace, 'source_namespace': namespace,
                'rubric_version': 'fixture', 'targets': [{'variant_id': run['variant_id'],
                    'asset_hash': run['asset_version'], 'run_ids': [run['run_id']], 'reviewers': list(ROSTER)}]}
    open_round(database, manifest)
    video = next(item for item in run['artifacts'] if item['artifact_type'] == 'video')
    config = next(item for item in run['artifacts'] if item['artifact_type'] == 'config_snapshot')
    ref = video['artifact_id']
    point = {'artifact_id': ref, 'seconds': 1.25}
    alice, bob, _ = selected
    submit(client, personal, alice, manifest, expected=422, evidence_ids=[ref],
           evidence_points=[{**point, 'seconds': -1}])
    submit(client, personal, alice, manifest, expected=422, evidence_ids=[ref],
           evidence_points=[point, point])
    submit(client, personal, alice, manifest, expected=409, evidence_points=[point])
    submit(client, personal, alice, manifest, expected=409, evidence_ids=[config['artifact_id']],
           evidence_points=[{**point, 'artifact_id': config['artifact_id']}])
    submit(client, personal, alice, manifest, evidence_ids=[ref], evidence_points=[point])
    submit(client, personal, bob, manifest)
    scene = next(item for item in detail(client, variant, manifest, alice).json()['runs'][0]['artifacts']
                 if item['artifact_id'] == ref)
    assert scene['channel'] == 'video' and scene['references'][0]['seconds'] == 1.25

    original = artifacts.hashlib.file_digest
    hashed = []
    def count_digest(file, algorithm):
        hashed.append(file.name)
        return original(file, algorithm)
    monkeypatch.setattr(artifacts.hashlib, 'file_digest', count_digest)
    assert queue(client, alice).json()['files'][0]['status'] == 'agreement'
    first_scan = hashed[:]
    assert sum(path.endswith('clip_visual.mp4') for path in first_scan) == 1
    assert queue(client, alice).json()['files'][0]['status'] == 'agreement'
    assert hashed == first_scan
    with database.connect() as conn:
        path = conn.execute('SELECT storage_uri FROM run_artifacts WHERE artifact_id=%s', (ref,)).fetchone()['storage_uri']
    stat = os.stat(path)
    with open(path, 'r+b') as file:
        file.write(b'X')
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert queue(client, alice).json()['files'][0]['status'] == 'evidence_required'
    assert hashed[len(first_scan):] == [path]
    assert queue(client, alice).json()['files'][0]['status'] == 'evidence_required'
    assert hashed[len(first_scan):] == [path]
    assert detail(client, variant, manifest, alice).json()['status'] == 'evidence_required'
    assert detail(client, variant, manifest, alice, 'review-publication').json() == {'state': 'evidence_required'}
    os.unlink(path)
    assert queue(client, alice).json()['files'][0]['status'] == 'evidence_required'


def test_shared_queue_rechecks_session_after_verifying_files(database, client, case, selected, monkeypatch):
    _, _, _, manifest = case
    open_round(database, manifest)
    original = independent_reviews.verify_frozen_artifacts
    def expire_after_verification(*args, **kwargs):
        original(*args, **kwargs)
        monkeypatch.setattr(reviewers, 'MAX_AGE', timedelta(0))
    monkeypatch.setattr(independent_reviews, 'verify_frozen_artifacts', expire_after_verification)
    assert queue(client, selected[0]).status_code == 403


def test_upgrade_keeps_preexisting_reviews_and_default_off(database, client, case, selected):
    variant, personal, _, manifest = case
    open_round(database, manifest)
    alice, bob, _ = selected
    first = submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest)
    with database.connect() as conn:
        conn.execute('ALTER TABLE personal_asset_reviews DROP COLUMN evidence_points')
    assert detail(client, variant, manifest, alice).json()['status'] == 'agreement'
    assert client.get(personal, headers=alice).json()['assignment']['history'][0]['evidence_points'] == []
    submit(client, personal, alice, manifest, expected=409, supersedes_review_id=first['review_id'], memo='정정')
    initialize(database)
    initialize(database)
    assert client.get(personal, headers=alice).json()['assignment']['history'][0]['review_id'] == first['review_id']
    submit(client, personal, alice, manifest, supersedes_review_id=first['review_id'], memo='정정')

    configure(database, None)
    assert detail(client, variant, manifest, alice).status_code == 403
    assert queue(client, alice).status_code == 403

@pytest.fixture
def run_manifest(database, client, bundle, namespace, tmp_path):
    def make(stamps):
        runs = []
        for seed, (version, common_hash) in enumerate(stamps):
            source = shutil.copytree(bundle, tmp_path / f'protocol-seed-{seed}')
            condition = f'ramp{35 + seed * 10}deg'
            source_id = f'incline-cube-file-{condition}-s{seed}'
            stamp = {key: value for key, value in (
                ('common_version', version), ('common_hash', common_hash)) if value is not None}
            edit_meta(source/'meta.json', lambda data: data.update(
                run_id=source_id, condition=condition, seed=seed, **stamp))
            def set_identity(rows):
                for row in rows:
                    row.update(run_id=source_id, condition=condition, seed=str(seed))
            edit_csv(source/'summary.csv', set_identity)
            (source/'clip_visual.mp4').write_bytes(f'fixture clip for seed {seed}'.encode())
            imported = import_bundle(database, source, namespace, 'fixture')
            assert imported['status'] == 'imported', imported
            runs.append(client.get('/api/runs/'+imported['run_id']).json())
        first = runs[0]
        assert {run['variant_id'] for run in runs} == {first['variant_id']}
        manifest = {
            'schema_version': 1, 'round_id': namespace, 'source_namespace': namespace, 'rubric_version': 'fixture',
            'targets': [{'variant_id': first['variant_id'], 'asset_hash': first['asset_version'],
                         'run_ids': [run['run_id'] for run in runs], 'reviewers': list(ROSTER)}],
        }
        return '/api/variants/'+first['variant_id'], manifest, runs
    return make


@pytest.mark.parametrize('submissions', [1, 2, 3])
def test_existing_mixed_protocol_round_blocks_all_release_paths(
        database, client, selected, run_manifest, monkeypatch, submissions):
    # Reproduce a round and snapshots that existed before common-protocol validation.
    variant, manifest, runs = run_manifest([('v4.4', 'aaaaaaaa'), ('v4.4', 'bbbbbbbb')])
    if submissions == 3:
        manifest['targets'][0]['reviewers'].append(C)
    personal = variant+'/personal-review'
    saved_ids = []
    with monkeypatch.context() as previous:
        previous.setattr(independent_reviews, 'check_common_protocol', lambda runs: None, raising=False)
        open_round(database, manifest)
        for i, key in enumerate(selected[:submissions]):
            video = next(item for item in runs[i % 2]['artifacts'] if item['artifact_type'] == 'video')
            point = {'artifact_id': video['artifact_id'], 'seconds': (i+1)*0.55}
            saved = submit(client, personal, key, manifest, outcome='pass' if not i else 'fail',
                           reasons=['motion'], evidence_ids=[video['artifact_id']], evidence_points=[point])
            saved_ids.append(saved['review_id'])

    alice = selected[0]
    expected_keys = {'asset', 'asset_hash', 'round_id', 'rubric_version', 'status', 'evidence_issue'}
    for key in selected[:submissions]:
        page = queue(client, key).json()
        assert page['files'][0]['status'] == 'evidence_required'
        result = detail(client, variant, manifest, key).json()
        assert result['status'] == 'evidence_required'
        assert set(result) == expected_keys and result['evidence_issue'] == 'mixed_common_protocol'
        assert detail(client, variant, manifest, key, 'review-publication').json() == {'state': 'evidence_required'}

    blocked = submit(client, personal, alice, manifest, expected=409,
                     supersedes_review_id=saved_ids[0], memo='공통규약 정정 시험')
    assert '새 회차' in blocked['detail']
    for key, review_id in zip(selected, saved_ids):
        history = client.get(personal, headers=key).json()['assignment']['history']
        assert [item['review_id'] for item in history] == [review_id]

    close_round(database, manifest['round_id'], hold=True)
    assert detail(client, variant, manifest, alice).json()['status'] == 'evidence_required'
    with database.connect() as conn:
        snapshot = conn.execute('SELECT review_ids FROM asset_review_publications WHERE round_id=%s',
                                (manifest['round_id'],)).fetchone()
        assert {str(item) for item in (snapshot['review_ids'] if snapshot else [])} == (
            set(saved_ids) if submissions >= 2 else set())
    target = manifest['targets'][0]
    retry = {**manifest, 'round_id': manifest['round_id']+'-next',
             'targets': [{**target, 'run_ids': target['run_ids'][:1]}]}
    open_round(database, retry)
    assert detail(client, variant, retry, alice).json()['status'] == 'evaluating'
    assert detail(client, variant, manifest, alice).status_code == 404


@pytest.mark.parametrize(('stamps', 'compatible'), [
    ([('v4.4', 'AAAAAAAA'), ('v4.4', 'aaaaaaaa')], True),
    ([(None, None), (None, None)], True),
    ([('v4.4', None), ('v4.4', None)], True),
    ([('v4.4', 'aaaaaaaa'), ('v4.4', 'bbbbbbbb')], False),
    ([('v4.4', 'aaaaaaaa'), ('v4.5', 'aaaaaaaa')], False),
    ([('v4.4', 'aaaaaaaa'), ('v4.4', None)], False),
    ([('v4.4', 'aaaaaaaa'), (None, None)], False),
    ([('v4.4', None), ('v4.5', None)], False),
    ([(None, 'aaaaaaaa'), (None, 'bbbbbbbb')], False),
    ([('v4.4', 'aaaaaaaa'), ('v4.4', 'aaaaaaaa'), ('v4.4', 'bbbbbbbb')], False),
])
def test_assignment_checks_protocol_stamp_by_file(database, client, selected, run_manifest, stamps, compatible):
    variant, manifest, runs = run_manifest(stamps)
    if not compatible:
        with pytest.raises(ValueError, match='공통규약'):
            open_round(database, manifest)
        # The entire assignment rolls back, including its round ID.
        with database.connect() as conn:
            assert conn.execute('SELECT 1 FROM asset_review_rounds WHERE round_id=%s',
                                (manifest['round_id'],)).fetchone() is None
        return
    open_round(database, manifest)
    for run, key in zip(runs, selected):
        video = next(item for item in run['artifacts'] if item['artifact_type'] == 'video')
        submit(client, variant+'/personal-review', key, manifest, evidence_ids=[video['artifact_id']])
    result = detail(client, variant, manifest, selected[0]).json()
    assert result['status'] == 'agreement'
    assert [(run['condition'], run['seed']) for run in result['runs']] == [('ramp35deg', 0), ('ramp45deg', 1)]

@pytest.mark.parametrize('endpoint', ['queue', 'shared-review', 'review-publication'])
@pytest.mark.parametrize('change', ['hold', 'next', 'next-unassigned', 'end', 'disable', 'publish'])
def test_delayed_shared_reads_use_committed_scope_and_publication(
        database, client, selected, case, monkeypatch, endpoint, change):
    variant, personal, _, manifest = case
    alice, bob, _ = selected
    open_round(database, manifest)
    submit(client, personal, alice, manifest)
    if change != 'publish':
        submit(client, personal, bob, manifest, outcome='fail', reasons=['motion'])

    next_round = {**manifest, 'round_id': manifest['round_id']+'-next'}
    if change == 'next-unassigned':
        next_round['targets'] = [{**manifest['targets'][0], 'reviewers': [B, C]}]
    entered, proceed = Event(), Event()
    original = independent_reviews.verify_frozen_artifacts

    def pause_verification(*args, **kwargs):
        if not entered.is_set():
            entered.set()
            assert proceed.wait(10)
        return original(*args, **kwargs)

    def read():
        if endpoint == 'queue':
            return queue(client, alice)
        return detail(client, variant, manifest, alice, endpoint)

    def commit_change():
        if change == 'hold':
            close_round(database, manifest['round_id'], hold=True)
        elif change in ('next', 'next-unassigned'):
            close_round(database, manifest['round_id'])
            open_round(database, next_round)
        elif change == 'end':
            assert client.delete('/api/reviewer-session', headers=alice).status_code == 200
        elif change == 'disable':
            configure(database, None)
        else:
            submit(client, personal, bob, manifest, outcome='fail', reasons=['motion'])

    monkeypatch.setattr(independent_reviews, 'verify_frozen_artifacts', pause_verification)
    with ThreadPoolExecutor(max_workers=2) as pool:
        delayed = pool.submit(read)
        try:
            assert entered.wait(6)
            # The change must commit before evidence verification is released.
            pool.submit(commit_change).result(timeout=4)
        finally:
            proceed.set()
        response = delayed.result(timeout=6)

    result = response.json()
    if change in ('end', 'disable'):
        assert response.status_code == 403
        assert set(result) == {'detail'}
    elif endpoint == 'queue':
        assert response.status_code == 200
        if change == 'next-unassigned':
            assert result == {'available': False, 'files': [], 'has_more': False}
        else:
            expected_round = next_round if change == 'next' else manifest
            status = {'hold': 'awaiting_more', 'next': 'evaluating', 'publish': 'mixed'}[change]
            assert [(row['round_id'], row['status']) for row in result['files']] == [
                (expected_round['round_id'], status)]
    elif endpoint == 'review-publication':
        assert response.status_code == 200
        expected = {'state': 'waiting'} if change != 'publish' else {
            'state': 'published', 'outcomes': {'pass': 1, 'fail': 1, 'inconclusive': 0}}
        assert result == expected
    elif change in ('next', 'next-unassigned'):
        assert response.status_code == 404
        assert set(result) == {'detail'}
    elif change == 'hold':
        assert response.status_code == 200 and result['status'] == 'awaiting_more'
        assert not {'outcomes', 'reasons', 'runs'} & result.keys()
    else:
        assert response.status_code == 200 and result['status'] == 'mixed'
        assert result['outcomes'] == {'pass': 1, 'fail': 1, 'inconclusive': 0}
        assert result['runs']


def test_queue_sorts_public_cases_by_fail_ratio(database, client, bundle, case, selected, namespace, tmp_path):
    variant, personal, run, manifest = case
    other = 'other-' + namespace
    second = shutil.copytree(bundle, tmp_path / 'second')
    edit_meta(second / 'meta.json', lambda data: data.update(fixture_case=other))
    record = import_bundle(database, second, other, 'fixture')
    run2 = client.get('/api/runs/' + record['run_id']).json()
    reviewers = [*manifest['targets'][0]['reviewers'], C]
    manifest = {**manifest, 'source_namespace': [namespace, other], 'targets': [
        {**manifest['targets'][0], 'reviewers': reviewers},
        {'variant_id': run2['variant_id'], 'asset_hash': run2['asset_version'],
         'run_ids': [run2['run_id']], 'reviewers': reviewers}]}
    open_round(database, manifest)
    personal2 = '/api/variants/' + run2['variant_id'] + '/personal-review'
    for key, outcome in zip(selected, ['pass', 'pass', 'fail']):
        submit(client, personal, key, manifest, outcome=outcome, reasons=['motion'] if outcome == 'fail' else [])
    for key, outcome in zip(selected[:2], ['fail', 'fail']):
        submit(client, personal2, key, manifest, outcome=outcome, reasons=['motion'])

    def order(sort):
        files = queue(client, selected[0], limit=24, sort=sort).json()['files']
        return [(row['variant_id'], row['status'], row.get('outcomes')) for row in files]

    # The second file is not public yet: it keeps no counts and sorts after every public case.
    assert order('fail_ratio') == [
        (run['variant_id'], 'mixed', {'pass': 2, 'fail': 1, 'inconclusive': 0}),
        (run2['variant_id'], 'evaluating', None)]
    submit(client, personal2, selected[2], manifest, outcome='pass')
    assert order('fail_ratio') == [
        (run2['variant_id'], 'mixed', {'pass': 1, 'fail': 2, 'inconclusive': 0}),
        (run['variant_id'], 'mixed', {'pass': 2, 'fail': 1, 'inconclusive': 0})]
    assert order('fail_ratio_asc') == order('fail_ratio')[::-1]
    assert sorted(order('default')) == sorted(order('fail_ratio'))
    assert queue(client, selected[0], limit=1, sort='fail_ratio').json()['files'][0]['variant_id'] == run2['variant_id']
    assert queue(client, selected[0], limit=1, offset=1, sort='fail_ratio').json()['files'][0]['variant_id'] == run['variant_id']
    assert queue(client, selected[0], sort='names').status_code == 422


def test_reopen_withdraws_comparisons_opened_by_the_close(database, client, case, selected):
    variant, personal, run, manifest = case
    manifest = {**manifest, 'targets': [{**manifest['targets'][0],
                                         'reviewers': [*manifest['targets'][0]['reviewers'], C]}]}
    open_round(database, manifest)
    for key in selected[:2]:
        submit(client, personal, key, manifest)
    with pytest.raises(ValueError):
        independent_reviews.reopen_round(database, manifest['round_id'])   # still open

    close_round(database, manifest['round_id'])
    assert 'opinions' in detail(client, variant, manifest, selected[0]).json()
    independent_reviews.reopen_round(database, manifest['round_id'])
    reopened = detail(client, variant, manifest, selected[0]).json()
    assert 'outcomes' not in reopened and 'opinions' not in reopened
    submit(client, personal, selected[2], manifest, outcome='fail', reasons=['motion'])
    assert detail(client, variant, manifest, selected[0]).json()['outcomes'] == {'pass': 2, 'fail': 1, 'inconclusive': 0}

    # A full comparison survives another reopen; a saved discussion blocks it.
    close_round(database, manifest['round_id'])
    independent_reviews.reopen_round(database, manifest['round_id'])
    assert detail(client, variant, manifest, selected[0]).json()['outcomes']['fail'] == 1
    close_round(database, manifest['round_id'])
    with database.connect() as conn:
        conn.execute('''INSERT INTO asset_review_discussions
            (discussion_id,round_id,variant_id,recorder_id,recorder_name,note)
            VALUES (gen_random_uuid(),%s,%s,%s,%s,'논의')''', (manifest['round_id'], run['variant_id'], A, ROSTER[A]))
    with pytest.raises(ValueError, match='논의'):
        independent_reviews.reopen_round(database, manifest['round_id'])
