"""Synthetic result.json/poses.npz examples following isaac_env_extra's motion writer."""
import json
import math

from fastapi.testclient import TestClient
import numpy as np
import pytest

from simasset_review.api import create_app
from simasset_review.batch import audit
from simasset_review.bundle import parse, snapshot
from simasset_review.case_ranking import _run_event
from simasset_review.db import import_bundle
from simasset_review.review_hints import check_rubrics
from test_extra_bundle import edit, reference_tar


def motion(root, test='spin', engine='ovphysx-cpu', count=None, **updates):
    spin = test == 'spin'
    condition = 'geom_axis_min' if spin else 'yaw90'
    folder = root/test/'jar'/f'{condition}_seed0'
    folder.mkdir(parents=True)
    bodies = ['/World/Asset/Model/Jar', '/World/Asset/Model/Lid'][:count or (1 if spin else 2)]
    poses = np.zeros((5, len(bodies), 7))
    poses[:, :, 3] = 1.
    np.savez_compressed(folder/'poses.npz', t=np.arange(1, 6)*.002, poses=poses, bodies=bodies)
    if spin:
        metrics = dict(spin_body='Jar', hidden_parts=['Lid'], omega_rev_s=2., axis_role='min=mid',
                       expected_stable='undefined', inertia_authored=False, decl_vs_geom_axis_deg=None,
                       inertia_ratio=None, com_offset_mm=.25, axis_tilt_deg=-.3, omega_measured_rad_s=12.56,
                       axis_dev_max_deg=12., axis_dev_final_deg=5., t_dev_10deg_s=.008)
    else:
        metrics = dict(settle_time_s=None, root_tilt_deg=45., max_floor_penetration_mm=.1,
                       final_floor_penetration_mm=0., start_jump_part='Lid', start_jump_mm=.2,
                       loose_part_shift_mm={'Lid': 3.}, travel_m=1., body_len_slope_mm=150., travel_clamped=False,
                       root_slide_mm=12., root_max_tilt_on_ramp_deg=30., root_reached_floor=False,
                       floor_time_s=None, max_ramp_penetration_mm=.2)
    doc = dict(asset_id='jar', kind='parts', test=test, condition=condition, seed=0, usd_sha256='a'*64,
               status='ok' if spin else 'unsettled', engine=engine, engine_version='fixture',
               video_frames=0, video_fps=60, video_status='not_requested', joints=[], root_part=bodies[0],
               released_world_joints=[], joint_state_added=[], metrics=dict(metrics, duration_s=.01, **updates))
    (folder/'result.json').write_text(json.dumps(doc))
    return folder


def test_root_incline_measures_the_root_and_keeps_every_pose(tmp_path):
    source = motion(tmp_path, 'incline')
    run = parse(*snapshot(source, tmp_path/'store'))
    assert run.config['measurement_scope'] == 'root_on_ramp' and len(run.config['bodies']) == 2
    assert run.meta['metrics']['loose_part_shift_mm'] == {'Lid': 3.}
    metrics = {m['name']: m for m in run.metrics}
    assert metrics['root_slide_mm']['value'] == .012
    assert metrics['root_max_tilt_on_ramp_deg']['value'] == pytest.approx(math.pi/6)
    assert metrics['root_reached_floor']['value'] == 0 and not metrics['floor_time_s']['valid']


def test_spin_only_records_the_body_and_preserves_undefined(tmp_path):
    source = motion(tmp_path)
    run = parse(*snapshot(source, tmp_path/'store'))
    assert run.config['measurement_scope'] == 'body_only' and run.config['hidden_parts'] == ['Lid']
    assert run.config['bodies'] == [run.config['root_part']] and run.config['spin_body'] == 'Jar'
    m = {m['name']: m for m in run.metrics}
    assert m['omega_rev_s']['value'] == pytest.approx(4 * math.pi)
    assert m['omega_measured_rad_s']['value'] == 12.56 and m['omega_measured_rad_s']['unit'] == 'rad/s'
    assert m['expected_stable']['raw_value'] == 'undefined' and not m['expected_stable']['valid']
    assert not m['inertia_ratio']['valid'] and m['inertia_authored']['value'] == 0
    assert run.meta == json.loads((source/'result.json').read_text())


@pytest.mark.parametrize('test,changes,code', [
    ('spin', dict(count=2), 'invalid_npz'), ('incline', dict(count=1), 'invalid_npz'),
    ('spin', dict(hidden_parts=['Jar']), 'metadata_mismatch'),
    ('spin', dict(hidden_parts=[]), 'metadata_mismatch'),
    ('spin', dict(spin_body='Other'), 'metadata_mismatch'),
    ('spin', dict(axis_role='max=mid'), 'metadata_mismatch'),
    ('spin', dict(inertia_ratio=1.), 'metadata_mismatch'),
    ('spin', dict(expected_stable=True), 'invalid_boolean'),
    ('spin', dict(t_dev_10deg_s=.1), 'timeseries_alignment'),
    ('incline', dict(root_reached_floor=True), 'metadata_mismatch'),
    ('incline', dict(root_reached_floor=True, floor_time_s=.02), 'timeseries_alignment'),
    ('incline', dict(travel_clamped=1), 'invalid_boolean'),
    ('incline', dict(unknown=12.), 'metric_or_unit'),
])
def test_scope_and_metric_mismatch(tmp_path, test, changes, code):
    assert audit(motion(tmp_path, test, **changes))['issue_counts'] == {code: 1}


def test_cpu_is_not_isaac_and_cannot_claim_a_render_or_soft_run(tmp_path):
    folder = motion(tmp_path)
    assert audit(folder)['records'][0]['engine'] == 'ovphysx-cpu'
    edit(folder, video_status='pending')
    assert audit(folder)['issue_counts'] == {'invalid_video': 1}
    edit(folder, kind='volume')
    assert audit(folder)['issue_counts'] == {'unsupported_engine': 1}
    edit(folder, engine='isaac_sim')
    assert audit(folder)['issue_counts'] == {'unsupported_profile': 1}


def test_motion_api_keeps_engine_and_scope_for_local_and_reference_imports(tmp_path, database, namespace):
    fixture = motion(tmp_path/'cpu', expected_stable='1', axis_role='min')
    cpu = import_bundle(database, fixture, namespace, 'fixture')
    assert cpu['status'] == 'imported'
    remote = 'isaac_extra-' + namespace
    source = motion(tmp_path/'results'/remote, engine='isaac_sim')
    rel = source.relative_to(tmp_path).as_posix()
    with TestClient(create_app(database)) as client:
        params = dict(namespace=remote, source=rel, origin='local_reproduction')
        uploaded = client.post('/api/imports', params=params, content=reference_tar(source, rel)).json()
        assert uploaded['status'] == 'imported'
        rows = client.get('/api/runs', params={'test':'spin', 'asset':'jar'}).json()
        for result, engine in [(cpu, 'ovphysx-cpu'), (uploaded, 'isaac_sim')]:
            row = next(r for r in rows if r['run_id'] == result['run_id'])
            detail = client.get('/api/runs/' + row['run_id']).json()
            assert row['engine'] == detail['engine'] == engine
            assert detail['config']['measurement_scope'] == 'body_only'
            assert detail['config']['hidden_parts'] == ['Lid']
            assert row['protocol_version'].endswith('parts-body_only')
            assert not client.get('/api/runs/' + row['run_id'] + '/cohort').json()['scope']['complete']
    with database.connect() as conn:
        scopes = conn.execute('''SELECT DISTINCT comparison_scope FROM v_run_metrics
            WHERE run_id=ANY(%s::uuid[])''', ([cpu['run_id'], uploaded['run_id']],)).fetchall()
    assert any('ovphysx-cpu' in row['comparison_scope'] for row in scopes)
    assert any('Isaac Sim' in row['comparison_scope'] for row in scopes)


def test_no_whole_asset_hints_or_event_matches_for_body_spin_and_root_incline():
    run = dict(run_id='x', test_type='spin', condition='geom_axis_min', seed=0, status='completed',
               execution_status='completed', metrics={'axis_dev_max_deg': 100., 'expected_stable': 1},
               units={'axis_dev_max_deg': '°'})
    rubric = dict(rubric_id='axis', name='spin', criterion='spin', checks=[
        dict(tests=['spin'], metric='axis_dev_max_deg', op='>', value=90, unit='deg', label='spin')])
    for example, expected in [(run, 'hit'), (dict(run, extra_kind='parts'), 'not_run')]:
        assert check_rubrics([rubric], [example], {'x': {'axis_dev_max_deg': (100, 'deg')}})[0]['status'] == expected
        assert _run_event(example, 'turn90', '>', 90) == (expected == 'hit')
    assert not _run_event(dict(run, test_type='incline', extra_kind='parts'), 'mu_missing', None, None)
