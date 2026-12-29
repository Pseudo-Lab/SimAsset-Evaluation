import shutil
from uuid import uuid4

from fastapi.testclient import TestClient
from conftest import edit_csv, edit_meta
from simasset_review import api
from simasset_review.cohort import comparison
from simasset_review.db import Settings, import_bundle
from test_probe import probe


def sample(name, seed, value, **changes):
    return {
        'run_id': name + str(seed), 'variant_id': name, 'asset': name, 'asset_version': 'a'*64,
        'seed': seed, 'execution_status': 'completed', 'source_status': 'ok',
        'metric_name': 'peak_pen', 'valid': True, 'invalid_reason': None, 'raw_value': value,
        'raw_unit': 'mm', 'metric_value': 0.001, 'memo': 'private', **changes,
    }


def test_raw_units_statuses_and_axis_membership():
    anchor = sample('a', 0, '1.25') | {'metric_rules': {'peak_pen': 'mm', 'jitter': 'mm/s', 'note': ''}}
    rows = [anchor, sample('a', 1, '0'), sample('b', 0, '1', raw_unit='m'),
            sample('c', 0, 'nan', valid=False, invalid_reason='source_missing_or_undefined'),
            sample('d', 0, 'bad'), sample('e', 0, '0', execution_status='skipped', asset_version=None),
            sample('f', 0, '0', execution_status='error'), sample('g', 0, '0', source_status='diverged'),
            sample('h', 0, '1'), sample('h', 0, '1', run_id='duplicate')]
    result = comparison(anchor, rows, {})
    assert [row['seed'] for row in result['seeds']] == [0, 1]
    assert [row['metrics']['peak_pen']['value'] for row in result['seeds']] == [1.25, 0]
    assert [row['metrics']['peak_pen']['status'] for row in result['assets']] == [
        'ok', 'unit_mismatch', 'missing', 'invalid', 'skipped', 'error', 'error', 'ambiguous', 'ambiguous']
    assert result['assets'][0]['metrics']['jitter']['status'] == 'missing'
    assert result['ranges']['peak_pen'] == {'min': 0, 'max': 1.25, 'count': 2, 'unit': 'mm'}
    assert result['ranges']['jitter'] == {'min': None, 'max': None, 'count': 0, 'unit': 'mm/s'}
    assert 'private' not in str(result) and 'note' not in result['assets'][0]['metrics']


def test_pick_outcomes_exclusions_and_recorded_properties():
    anchor = sample('a', 0, '0', metric_name='success', raw_unit='bool') | {
        'test_type': 'pick', 'metric_rules': {'success': 'bool', 'fail_phase': '', 'fail_code': '',
                                              'mass_kg': 'kg', 'required_mu': ''},
        'raw_meta': {'asset': {'mass_kg': .15, 'friction': [.7, .005, .0001], 'path': 'private'}},
    }
    rows = [anchor,
            sample('a', 0, 'lift', metric_name='fail_phase', raw_unit=''),
            sample('a', 0, 'F4', metric_name='fail_code', raw_unit=''),
            sample('a', 0, '0.1', metric_name='mass_kg', raw_unit='kg'),
            sample('a', 0, '0.8', metric_name='required_mu', raw_unit=''),
            sample('a', 1, '1', metric_name='success', raw_unit='bool'),
            sample('a', 1, '-', metric_name='fail_phase', raw_unit=''),
            sample('a', 1, 'private', metric_name='fail_code', raw_unit=''),
            sample('a', 2, '0', metric_name='success', raw_unit='bool', execution_status='skipped'),
            sample('a', 2, 'precheck', metric_name='fail_phase', raw_unit='')]
    data = comparison(anchor, rows, {})
    failed, passed, skipped = data['seeds']
    assert (failed['fail_phase'], failed['fail_code']) == ('lift', 'F4')
    assert passed['fail_phase'] is passed['fail_code'] is None
    assert skipped['fail_phase'] == 'precheck' and skipped['metrics']['success']['status'] == 'skipped'
    assert skipped['metrics']['success']['value'] is None
    assert 'success' not in data['ranges']
    assert data['physics'] == {
        'mass_kg': {'value': .1, 'unit': 'kg', 'source': 'summary.csv · mass_kg'},
        'friction': {'value': [.7, .005, .0001], 'unit': '', 'source': 'meta.json · asset.friction'},
    }
    assert 'private' not in str(data)


def test_unknown_material_is_not_inferred():
    anchor = sample('a', 0, '0.7', metric_name='mu_applied', raw_unit='') | {
        'metric_rules': {'mu_applied': '', 'mass_kg': 'kg'},
        'raw_meta': {'asset': {'mass_kg': 'unknown', 'friction': [.5, None, .0001]}},
    }
    result = comparison(anchor, [anchor], {})
    assert result['physics'] == {'mu_applied': {'value': .7, 'unit': '', 'source': 'summary.csv · mu_applied'}}


def test_endpoint_no_store_and_not_found(tmp_path, monkeypatch):
    client = TestClient(api.create_app(Settings(tmp_path, '')))
    path = f'/api/runs/{uuid4()}/cohort'
    monkeypatch.setattr(api, 'cohort', lambda *args: None)
    assert client.get(path).status_code == 404
    monkeypatch.setattr(api, 'cohort', lambda *args: {'assets': [], 'seeds': []})
    result = client.get(path)
    assert result.status_code == 200
    assert result.headers['Cache-Control'] == 'no-store'


def test_cohort_scope(database, bundle, namespace, tmp_path):
    def add(run, asset='cube', seed=0, batch=namespace, origin='fixture', **changes):
        source = tmp_path/run
        shutil.copytree(bundle, source)
        meta = {'run_id': run, 'seed': seed, 'common_hash': 'a1b2c3d4', 'common_version': '3.0'} | changes
        edit_meta(source/'meta.json', lambda data: data.update(meta))
        def update(rows):
            for row in rows:
                row.update(run_id=run, asset_id=asset, seed=seed, condition=meta.get('condition', 'ramp45deg'))
        edit_csv(source/'summary.csv', update)
        result = import_bundle(database, source, batch, origin)
        assert result['status'] == 'imported', result
        return result['run_id']

    current = add('current')
    peer = add('peer', 'b', common_hash='A1B2C3D4')
    sibling = add('sibling', seed=2)
    add('outside', 'b', seed=1)
    for name, diff in [
        ('other-namespace', {'batch': namespace+'-other'}), ('other-origin', {'origin': 'local_reproduction'}),
        ('other-version', {'common_version': '3.1'}), ('other-hash', {'common_hash': '87654321'}),
        ('other-engine', {'mujoco': '3.16.0'}), ('other-step', {'timestep': .001}),
        ('other-repeat', {'repeat': 1}), ('other-condition', {'condition': 'yaw90'}),
        ('other-protocol', {'git_dirty': False}),
    ]:
        add(name, name, **diff)
    client = TestClient(api.create_app(database))
    result = client.get(f'/api/runs/{current}/cohort')
    assert result.status_code == 200, result.text
    data = result.json()
    assert data['scope']['complete'] is True
    assert {row['run_id'] for row in data['assets']} == {current, peer}
    assert [row['run_id'] for row in data['seeds']] == [current, sibling]
    assert data['seeds'][0]['metrics']['peak_pen'] == {'value': 1.25, 'status': 'ok', 'unit': 'mm'}
    assert data['seeds'][0]['metrics']['theta_tip_pred_deg']['value'] == 45
    assert data['seeds'][0]['metrics']['accel_err_pct']['status'] == 'missing'
    assert 'motion_mode' not in data['seeds'][0]['metrics']
    assert 'reviewer' not in result.text and 'judgment' not in result.text


def test_missing_protocol_stamp_is_not_a_cohort(database, bundle, namespace):
    run_id = import_bundle(database, bundle, namespace, 'fixture')['run_id']
    data = TestClient(api.create_app(database)).get(f'/api/runs/{run_id}/cohort').json()
    assert data['scope']['complete'] is False
    assert len(data['assets']) == len(data['seeds']) == 1


def test_skipped_probe_without_asset_hash_still_counts(database, probe, namespace, tmp_path):
    edit_meta(probe/'meta.json', lambda data: data.update(common_hash='12345678', common_version='3.0'))
    current = import_bundle(database, probe, namespace, 'fixture')['run_id']
    skipped = tmp_path/'skipped'
    shutil.copytree(probe, skipped)
    (skipped/'timeseries.csv').unlink()
    (skipped/'timeseries_probe.csv').unlink()
    edit_meta(skipped/'meta.json', lambda data: data.update(run_id='other'))
    def skip(rows):
        for row in rows:
            row.update(run_id='other', asset_id='other', asset_sha256='', status='not_applicable')
    edit_csv(skipped/'summary.csv', skip)
    result = import_bundle(database, skipped, namespace, 'fixture')
    assert result['status'] == 'imported', result
    data = TestClient(api.create_app(database)).get(f'/api/runs/{current}/cohort').json()
    assert len(data['assets']) == 2 and len(data['seeds']) == 1
    row = next(row for row in data['assets'] if row['asset'] == 'other')
    assert row['asset_version'] is None
    assert row['metrics']['probe_depth'] == {'status': 'skipped', 'value': None, 'unit': 'mm'}
