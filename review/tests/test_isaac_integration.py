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
