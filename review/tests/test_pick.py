"""Exercise the v4.4 pick writer's normal, precheck, placement and loader paths."""
import csv
from uuid import UUID

from fastapi.testclient import TestClient
import pytest

from conftest import edit_meta
from simasset_review.api import create_app
from simasset_review.batch import audit
from simasset_review.bundle import PICK_FIELDS, PICK_PROFILE, STAMPED_SUMMARY_FIELDS
from simasset_review.db import get_run, import_bundle


def make_pick(path, status='ok', *, condition='rg6_160', code='-', phase='-', extra=()):
    rid = f'pick-cube-file-{condition}-s0'
    edit_meta(path/'meta.json', lambda m: m.update(
        run_id=rid, test='pick', condition=condition, gripper_condition=condition,
        git_dirty=False, mujoco='4.0.1', common_version='4.0', common_hash='b0037f09'))
    metrics = [('grasp_width_mm', '60', 'mm'), ('grasp_axis_deg', '90', 'deg'),
               ('visual_gap_mm', 'nan', 'mm'), ('pads_in_contact', '2', 'count'),
               ('precheck', 'too_wide' if phase == 'precheck' else 'ok', ''),
               ('fail_code', code, ''), ('fail_phase', phase, ''),
               ('success', int(status == 'ok' and code == '-'), 'bool'), *extra]
    with (path/'summary.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(STAMPED_SUMMARY_FIELDS)
        for metric in metrics:
            writer.writerow([rid, '4.0', 'b0037f09', 'cube', 'a'*64, 'pick', 'file',
                             condition, 0, status, *metric])
    with (path/'timeseries_pick.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(PICK_FIELDS)
        for i, t in enumerate([0, .002, .004]):
            writer.writerow([t, i if status == 'ok' else 0, 0, 0, 30, 10, 10, 0, 0, 0])
    return path


def test_pick_keeps_gripper_conditions_units_and_series_separate(database, bundle, namespace):
    first = import_bundle(database, make_pick(bundle, condition='rhp12_106'), namespace, 'fixture')
    second = import_bundle(database, make_pick(bundle, code='F5', phase='transport'), namespace, 'fixture')
    assert first['status'] == second['status'] == 'imported'
    assert first['run_id'] != second['run_id']
    assert import_bundle(database, bundle, namespace, 'fixture')['status'] == 'duplicate'
    with TestClient(create_app(database)) as client:
        url = '/api/runs/' + second['run_id']
        run = client.get(url).json()
        assert run['protocol_version'] == PICK_PROFILE and run['config']['condition'] == 'rg6_160'
        assert run['config']['common_hash'] == 'b0037f09' and not run['judgments']
        metrics = {m['metric_name']: m for m in run['metrics']}
        assert metrics['fail_code']['metric_text'] == 'F5' and metrics['fail_phase']['metric_text'] == 'transport'
        assert metrics['success']['valid'] and metrics['success']['metric_value'] == 0
        assert metrics['grasp_width_mm']['metric_value'] == pytest.approx(.06)
        assert metrics['grasp_axis_deg']['metric_value'] == pytest.approx(1.57079633)
        assert not metrics['visual_gap_mm']['valid']
        common = client.get(url + '/series').json()
        pick = client.get(url + '/series?channel=pick').json()
        assert [p['t'] for p in pick['points']] == [p['t'] for p in common['points']]
        assert pick['points'][-1]['phase'] == 2 and pick['units']['pad_pen_mm'] == 'mm'


@pytest.mark.parametrize('status,code,phase,execution', [
    ('not_applicable', '-', 'precheck', 'skipped'),
    ('error', 'F0', 'approach', 'error'),
    ('diverged', '-', '-', 'completed'),
])
def test_pick_non_evaluations_do_not_lower_success_rate(database, bundle, namespace, status, code, phase, execution):
    path = make_pick(bundle, status, code=code, phase=phase)
    result = import_bundle(database, path, namespace, 'fixture')
    run = get_run(database, UUID(result['run_id']))
    assert run['source_status'] == status and run['execution_status'] == execution
    success = next(m for m in run['metrics'] if m['metric_name'] == 'success')
    assert not success['valid'] and success['metric_value'] is None and success['raw_value'] == '0'
    assert success['invalid_reason'] == 'pick_not_evaluated'
    assert 'timeseries_pick.csv' in {a['filename'] for a in run['artifacts']}


@pytest.mark.parametrize('column,value,code', [
    ('t', '.003', 'pick_alignment'), ('phase', '9', 'pick_observation'),
    ('phase', '0', 'pick_observation'), ('pad_contacts', '1.5', 'pick_observation'),
    ('pad_pen_mm', '-1', 'pick_observation'), ('palm_contact', '2', 'pick_observation'),
    ('grip_x_mm', 'nan', 'invalid_number'),
])
def test_pick_invalid_observations_are_blocked(bundle, column, value, code):
    path = make_pick(bundle)/'timeseries_pick.csv'
    rows = path.read_text().splitlines()
    last = rows[-1].split(',')
    last[PICK_FIELDS.index(column)] = value
    path.write_text('\n'.join([*rows[:-1], ','.join(last)]))
    assert audit(bundle)['records'][0]['code'] == code


def test_pick_rejects_wrong_gripper_missing_file_and_loader_leftovers(bundle):
    make_pick(bundle)
    edit_meta(bundle/'meta.json', lambda m: m.update(gripper_condition='rhp12_106'))
    assert audit(bundle)['records'][0]['code'] == 'metadata_mismatch'
    make_pick(bundle, 'missing_inertial')
    assert audit(bundle)['records'][0]['code'] == 'unexpected_trajectory'
    make_pick(bundle)
    (bundle/'timeseries_pick.csv').unlink()
    assert audit(bundle)['records'][0]['code'] == 'missing_file'
    make_pick(bundle, extra=[('lift_slip_mm', '3', 'm')])
    assert audit(bundle)['records'][0]['code'] == 'metric_or_unit'
    make_pick(bundle)
    edit_meta(bundle/'meta.json', lambda m: m.pop('git_dirty'))
    assert audit(bundle)['records'][0]['code'] == 'unsupported_profile'


def test_precheck_rejects_stale_later_phases(bundle):
    path = make_pick(bundle, 'not_applicable', phase='precheck')/'timeseries_pick.csv'
    path.write_text(path.read_text().replace('0.004,0,', '0.004,1,'))
    assert audit(bundle)['records'][0]['code'] == 'unexpected_trajectory'


def test_foreign_pick_csv_is_not_served_as_validated_series(database, bundle, namespace):
    (bundle/'timeseries_pick.csv').write_text('unrelated\ntext\n')
    result = import_bundle(database, bundle, namespace, 'fixture')
    with TestClient(create_app(database)) as client:
        response = client.get('/api/runs/' + result['run_id'] + '/series?channel=pick')
        assert response.status_code == 200 and response.json()['points'] == []
