"""Exercise writer-compatible folders across the HTTP, DB and Grafana boundaries."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from simasset_review.api import create_app, drop_tilt
from simasset_review.db import import_bundle, list_runs
from simasset_review.independent_reviews import (MixedCommonProtocol, check_common_protocol,
                                                 frozen_runs, round_candidates)
from test_isaac_bundle import write_run, change_meta
from test_remote_import import run_tar


@pytest.mark.parametrize('quaternion, angle', [
    ((1, 0, 0, 0), 0), ((0, 0, 0, -1), 0), ((0, 1, 0, 0), 180),
    ((.707107, 0, -.707107, 0), 90), ((0, 0, 0, 0), None), ((1, 1, 0, 0), None),
])
def test_drop_tilt_preserves_zero_and_rejects_invalid_rotation(quaternion, angle):
    row = dict(zip(('qw', 'qx', 'qy', 'qz'), quaternion))
    assert drop_tilt(row) == pytest.approx(angle)


def test_isaac_remote_upload_keeps_source_and_checks_path(tmp_path, database, namespace):
    source = write_run(tmp_path/'results', 'incline')
    rel = source.relative_to(tmp_path).as_posix()
    params = dict(source=rel, namespace=namespace, origin='team_shared')
    with TestClient(create_app(database)) as client:
        def post(path=rel):
            return client.post('/api/imports', params={**params, 'source': path}, content=run_tar(source)).json()

        for bad in ('r2', 'r3'):
            assert post(rel.replace('-r1-', f'-{bad}-'))['code'] == 'batch_path_mismatch'
        new = post()
        assert new['status'] == 'imported'
        assert post()['status'] == 'duplicate'
        detail = client.get('/api/runs/'+new['run_id']).json()
        assert detail['raw_meta'] == json.loads((source/'meta.json').read_text())
        assert detail['engine'] == 'isaac_sim' and detail['engine_version'] == '6.2.0'
        assert detail['engine_variant'] == 'native' and detail['repeat'] == 1
        assert detail['source_run_id'] == detail['batch']+'/'+detail['raw_meta']['run_id']
        assert detail['physics_dt'] == .002
        change_meta(source, note='changed')
        assert post()['status'] == 'conflict'


def test_isaac_scope_separates_repeat_variant_date_and_duplicate_namespaces(tmp_path, database, namespace):
    root = tmp_path/'results'
    first = write_run(root)
    sources = [first, write_run(root, repeat=2), write_run(root, variant='r0'),
               write_run(root, day='20261222'), first]
    runs = [import_bundle(database, f, namespace if i < 4 else namespace+'-copy', 'fixture')
            for i, f in enumerate(sources)]
    ids = [row['run_id'] for row in runs]
    assert len(set(ids)) == 5
    listing = [row for row in list_runs(database, asset='cube') if str(row['run_id']) in ids]
    assert len(listing) == 5
    assert {(r['engine_variant'], r['repeat']) for r in listing} == {('native', 1), ('native', 2), ('r0', 1)}
    dashboard = json.loads((Path(__file__).parents[1]/'grafana/asset-compare.json').read_text())
    query = next(p for p in dashboard['panels'] if p['id'] == 4)['targets'][0]['rawSql']
    query = query.replace('${test}', 'drop').replace('${metric}', 'mass_kg').replace('${scale}', '1')
    query = query.replace('${condition:sqlstring}', "'base'").replace('${protocol:sqlstring}', '%s')
    with database.connect() as conn:
        scopes = conn.execute('SELECT run_id::text, comparison_scope FROM v_run_metrics WHERE run_id=ANY(%s::uuid[])',
                              (ids,)).fetchall()
        assert len({r['comparison_scope'] for r in scopes}) == 5
        for scope in scopes:
            rows = conn.execute(query, (scope['comparison_scope'],)).fetchall()
            assert [str(r['run_id']) for r in rows] == [scope['run_id']]
        group = round_candidates(database, namespace)[0]
        assert len(group['runs']) == 4
        with pytest.raises(MixedCommonProtocol):
            check_common_protocol(group['runs'])
        frozen = frozen_runs(conn, group['variant_id'], [namespace], ids[:4])
        assert len(frozen) == 4
        check_common_protocol(frozen[:1])
        with pytest.raises(MixedCommonProtocol):
            check_common_protocol(frozen)


def test_isaac_plan_checks_repeat_and_engine_and_rejects_bad_contact(tmp_path):
    from simasset_review.batch import audit

    root = tmp_path/'results'
    source = write_run(root, test='incline')
    plan = tmp_path/'plan.json'
    run = dict(path=source.relative_to(root).as_posix(), test='incline', asset_id='cube', seed=0,
               condition='yaw90', engine='isaac_sim', engine_variant='native', repeat=1,
               engine_version='6.2.0', batch=source.parents[2].name)
    def check(**overrides):
        plan.write_text(json.dumps(dict(schema_version=1, runs=[run | overrides])))
        return audit(root, plan)['records'][0]
    assert check()['engine_variant'] == 'native'
    for wrong in ({'repeat': 2}, {'batch': 'another'}, {'engine': 'mujoco'}, {'engine_variant': 'r0'}):
        assert check(**wrong)['code'] == 'expected_identity'
    extra = source/'timeseries_incline.csv'
    extra.write_text(extra.read_text().replace('nan,1,0', 'nan,2,0'))
    assert check()['code'] == 'invalid_boolean'


@pytest.fixture
def isolated_review_db(tmp_path):
    from conftest import disposable_database
    from simasset_review.db import initialize
    with disposable_database(tmp_path/'state') as settings:
        initialize(settings)
        yield settings


def test_cross_date_assignment_keeps_old_submission_and_pins_each_source(tmp_path, isolated_review_db, namespace):
    database = isolated_review_db
    from simasset_review.independent_reviews import close_round, protected_variant_ids
    from simasset_review.reviewers import configure
    from test_reviewer_session import A, B, ROSTER, choose
    configure(database, ROSTER)
    sources = [write_run(tmp_path, 'drop'), write_run(tmp_path, 'spin', day='20261220')]
    batches = [p.parents[2].name for p in sources]
    for p, batch in zip(sources, batches):
        assert import_bundle(database, p, batch, 'team_shared')['status'] == 'imported'
    primary, later = [round_candidates(database, name)[0] for name in batches]

    def manifest(key, target, names):
        return dict(schema_version=1, round_id=key, source_namespace=names, rubric_version='test',
                    targets=[dict(variant_id=target['variant_id'], asset_hash=target['asset_hash'],
                                  run_ids=[r['run_id'] for r in target['runs']], reviewers=[A, B])])

    with TestClient(create_app(database)) as client:
        key = choose(client)
        path = '/api/variants/' + primary['variant_id'] + '/personal-review'
        old = manifest(namespace, primary, batches[:1])
        assert client.post('/api/ops/rounds', json=old).status_code == 200
        assert client.post(path, headers=key, json=dict(round_id=namespace, outcome='pass')).status_code == 201
        close_round(database, namespace, hold=True)

        def history():
            return client.get(path, headers=key, params={'round_id': namespace}).json()['assignment']['history']

        before = history()
        candidates = round_candidates(database, batches)
        assert len(candidates) == 1
        assert len(candidates[0]['runs']) == 2
        new = manifest(namespace+'-new', candidates[0], batches)
        assert client.post('/api/ops/rounds?check=true', json=new).status_code == 200
        assert client.post('/api/ops/rounds', json=new).status_code == 200
        assignment = client.get(path, headers=key).json()['assignment']
        assert not assignment['history']
        assert {r['source_variant_id'] for r in assignment['runs']} == {
            primary['variant_id'], later['variant_id']}
        assert history() == before
        with database.connect() as conn:
            assert later['variant_id'] in {str(v) for v in protected_variant_ids(conn)}
        duplicate = manifest(namespace+'-overlap', later, batches[1:])
        assert client.post('/api/ops/rounds', json=duplicate).status_code == 409
        assert client.post(path, headers=key, json=dict(round_id=new['round_id'], outcome='fail', reasons=['motion'])).status_code == 201
        assert history() == before
        assert client.get('/api/my-review-queue', headers=key).json()['rounds'][0]['files'][0]['submitted']


@pytest.mark.parametrize('change', ['hash', 'name', 'image', 'condition'])
def test_cross_date_assignment_never_combines_mismatched_sources(tmp_path, isolated_review_db, namespace, change):
    database = isolated_review_db
    from simasset_review.reviewers import configure
    from test_reviewer_session import A, B, ROSTER
    configure(database, ROSTER)
    first = write_run(tmp_path, 'drop')
    second = write_run(tmp_path, 'drop' if change == 'condition' else 'spin', day='20261220')
    if change == 'image':
        change_meta(second, engine_image='nvcr.io/nvidia/isaac-sim:6.2.0@sha256:'+'e'*64)
    batches = [p.parents[2].name for p in (first, second)]
    for p, batch in zip((first, second), batches):
        assert import_bundle(database, p, batch, 'team_shared')['status'] == 'imported'
    with database.connect() as conn:
        if change == 'hash':
            conn.execute('UPDATE asset_variants SET content_hash=%s WHERE asset_id IN (SELECT asset_id FROM assets WHERE source_namespace=%s)', ('b'*64, batches[1]))
        if change == 'name':
            conn.execute("UPDATE assets SET display_name='different' WHERE source_namespace=%s", (batches[1],))
    rows = round_candidates(database, batches)
    assert len(rows) == 2
    target = dict(variant_id=rows[0]['variant_id'], asset_hash=rows[0]['asset_hash'],
                  run_ids=[r['run_id'] for row in rows for r in row['runs']], reviewers=[A, B])
    manifest = dict(schema_version=1, round_id=namespace, source_namespace=batches,
                    rubric_version='test', targets=[target])
    with TestClient(create_app(database)) as client:
        assert client.post('/api/ops/rounds?check=true', json=manifest).status_code == 409
