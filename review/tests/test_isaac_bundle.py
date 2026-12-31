import csv
import json

import pytest

from simasset_review.batch import audit
from simasset_review.bundle import (FIELDS, STAMPED_SUMMARY_FIELDS, TS_FIELDS, TS_UNITS,
                                    InvalidBundle, parse, snapshot)


EXTRA_ROWS = {
    'drop': ('t,speed_mm_s,tilt_deg,on_floor,height_mm', '0,0,0,0,1000\n0.002,1,0,0,999\n'),
    'incline': ('t,s_along_mm,h_normal_mm,tilt_deg,v_contact_mm_s,on_ramp,on_floor',
                '0,0,0,0,nan,1,0\n0.002,1,0,1,1,1,0\n'),
    'settle': ('t,speed_mm_s,ang_speed_deg_s,tilt_deg,on_floor', '0,0,0,0,0\n0.002,1,0,0,1\n'),
    'spin': ('t,axis_dev_deg,omega_deg_s,energy_rel_pct,angmom_rel_pct', '0,0,720,0,0\n0.002,0.1,720,nan,nan\n'),
}


def write_run(root, test='drop', variant='native', repeat=1, day='20261219', status='ok'):
    batch = f'isaac_sim-6.2.0-{variant}-r{repeat}-{day}'
    condition = {'incline': 'yaw90', 'spin': 'geom_axis_min'}.get(test, 'base')
    source = root/batch/test/'cube'/f'file_{condition}_seed0'
    source.mkdir(parents=True)
    run_id = f'isaac-{test}-cube-file-{condition}-s0-{variant}-r{repeat}'
    meta = dict(engine='isaac_sim', engine_version='6.2.0', variant=variant, repeat=repeat,
                engine_image=f"nvcr.io/nvidia/isaac-sim:6.2.0@sha256:{'d' * 64}", batch=batch,
                run_id=run_id, test=test, condition=condition, seed=0, physics_dt=.002,
                common_version='isaac-0.1', common_hash='d567b2b5', git_dirty=None,
                conditions_sha256='c'*64, timeseries_units=TS_UNITS)
    (source/'meta.json').write_text(json.dumps(meta), encoding='utf-8')
    with (source/'summary.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(STAMPED_SUMMARY_FIELDS)
        writer.writerow([run_id, 'isaac-0.1', 'd567b2b5', 'cube', 'a'*64, test, 'file', condition,
                         0, status, 'mass_kg', '.1', 'kg'])
    with (source/'timeseries.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.writer(stream)
        writer.writerow(TS_FIELDS)
        if status == 'ok':
            for time, z in ((0, 1000), (.002, 999)):
                writer.writerow([time, 0, 0, z, 1, 0, 0, 0, 0, 0, -1, 0, 0, 0, 0, 0])
    if test in EXTRA_ROWS:
        header, rows = EXTRA_ROWS[test]
        (source/f'timeseries_{test}.csv').write_text(header + '\n' + (rows if status == 'ok' else ''), encoding='utf-8')
    return source


def change_meta(source, **changes):
    path = source/'meta.json'
    meta = json.loads(path.read_text(encoding='utf-8'))
    path.write_text(json.dumps(meta | changes), encoding='utf-8')


def read_bundle(source, store):
    return parse(*snapshot(source, store))


@pytest.mark.parametrize('test', EXTRA_ROWS)
def test_isaac_known_writer_profiles_preserve_engine_and_stamp(tmp_path, test):
    source = write_run(tmp_path/'results', test)
    bundle = read_bundle(source, tmp_path/'store')
    assert (bundle.simulator, bundle.engine_version, bundle.repeat_index) == ('Isaac Sim', '6.2.0', 1)
    assert bundle.profile == f'isaac-sim-{test}-v4-adapter-1'
    assert bundle.summary_stamp == {'common_version': 'isaac-0.1', 'common_hash': 'd567b2b5'}
    assert bundle.source_id == f"{bundle.meta['batch']}/{bundle.meta['run_id']}"
    assert bundle.asset_hash == 'a'*64
    assert bundle.metrics[0]['value'] == .1
    assert bundle.config['physics_dt'] == .002
    assert bundle.config['material'] == 'file'
    assert 'mujoco' not in bundle.meta and 'timestep' not in bundle.meta
    assert any('Git 작업 상태' in warning for warning in bundle.warnings)
    assert all('동기화 검증 제외' not in warning for warning in bundle.warnings)


def test_isaac_audit_separates_variants_repeats_and_batch_dates(tmp_path):
    root = tmp_path/'results'
    first, repeat, later, *variants = [
        write_run(root, variant=variant, repeat=repeat, day=day)
        for variant, repeat, day in [('native', 1, '20261219'), ('native', 2, '20261219'),
                                     ('native', 1, '20261222'), ('r0', 1, '20261219'),
                                     ('f1', 1, '20261219'), ('f1r0', 1, '20261219')]
    ]
    report = audit(root)
    assert report['valid_count'] == 6 and report['ready_for_import']
    assert len({r['source_run_id'] for r in report['records']}) == 6
    store = tmp_path/'store'
    configurations = [read_bundle(source, store).config for source in (first, repeat, later, *variants)]
    assert configurations[0] == configurations[1] == configurations[2]
    assert {config['variant'] for config in configurations} == {'native', 'r0', 'f1', 'f1r0'}


@pytest.mark.parametrize(('changes', 'code'), [
    ({'common_hash': '01234567'}, 'metadata_mismatch'),
    ({'asset_sha256': 'b'*64}, 'metadata_mismatch'),
    ({'asset': {'sha256': 'b'*64}}, 'metadata_mismatch'),
    ({'conditions_sha256': 'n/a'}, 'invalid_metadata'),
    ({'engine': []}, 'unsupported_engine'),
    ({'engine': 'other'}, 'unsupported_engine'),
    ({'engine_image': 'isaac-sim:6.2.0'}, 'missing_environment'),
    ({'engine_image': f"isaac-sim:6.1.0@sha256:{'d' * 64}"}, 'metadata_mismatch'),
    ({'mujoco': '4.0.1'}, 'metadata_mismatch'),
    ({'variant': {'native': True}}, 'invalid_metadata'),
    ({'repeat': True}, 'invalid_integer'),
    ({'repeat': 0}, 'invalid_metadata'),
    ({'seed': False}, 'invalid_integer'),
    ({'git_dirty': 'false'}, 'invalid_metadata'),
    ({'physics_dt': True}, 'missing_environment'),
    ({'physics_dt': 0}, 'missing_environment'),
    ({'timestep': .004}, 'metadata_mismatch'),
    ({'batch': 'isaac_sim-6.2.0-native-r1-20260230'}, 'invalid_batch'),
    ({'batch': '../isaac_sim-6.2.0-native-r1-20261219'}, 'invalid_batch'),
    ({'batch': 'isaac_sim-6.2.0-native-r2-20261219'}, 'invalid_batch'),
    ({'run_id': 'other'}, 'metadata_mismatch'),
])
def test_isaac_rejects_contradictory_or_malformed_metadata(tmp_path, changes, code):
    source = write_run(tmp_path/'results')
    change_meta(source, **changes)
    with pytest.raises(InvalidBundle) as error:
        read_bundle(source, tmp_path/'store')
    assert error.value.code == code


def test_isaac_matching_timestep_alias_remains_only_in_raw_metadata(tmp_path):
    source = write_run(tmp_path/'results')
    store = tmp_path/'store'
    original = read_bundle(source, store)
    change_meta(source, timestep=.002)
    edited = read_bundle(source, store)
    assert edited.meta['timestep'] == .002
    assert edited.config == original.config


def test_isaac_requires_stamped_summary_and_supported_test(tmp_path):
    source = write_run(tmp_path/'results')
    summary_path = source/'summary.csv'
    with summary_path.open(newline='', encoding='utf-8') as stream:
        rows = list(csv.DictReader(stream))
    with summary_path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(rows)
    store = tmp_path/'store'
    with pytest.raises(InvalidBundle) as error:
        read_bundle(source, store)
    assert error.value.code == 'csv_columns'
    with pytest.raises(InvalidBundle) as error:
        read_bundle(write_run(tmp_path/'results', test='pick'), store)
    assert error.value.code == 'unsupported_profile'


def add_metrics(source, *metrics):
    path = source/'summary.csv'
    with path.open(newline='', encoding='utf-8') as stream:
        base = next(csv.DictReader(stream))
    with path.open('a', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=STAMPED_SUMMARY_FIELDS)
        writer.writerows(base | {'metric': metric, 'value': value, 'unit': unit} for metric, value, unit in metrics)


def test_isaac_spin_keeps_undefined_axis_and_missing_inertia(tmp_path):
    source = write_run(tmp_path/'results', 'spin')
    note = 'inertia not authored in USD; PhysX derived it from the colliders'
    add_metrics(source, ('axis_role', 'min=mid', ''), ('expected_stable', 'undefined', 'bool'),
                ('inertia_ratio', 'nan', ''), ('axis_dev_max_deg', 180, 'deg'), ('note', note, ''))
    metrics = {m['name']: m for m in read_bundle(source, tmp_path/'store').metrics}
    assert metrics['axis_role']['text'] == 'min=mid'
    assert metrics['note']['text'] == note
    assert metrics['expected_stable']['value'] is None
    assert metrics['inertia_ratio']['value'] is None
    assert metrics['axis_dev_max_deg']['value'] == pytest.approx(3.14159265)


def test_isaac_spin_rejects_missing_axis_deviation(tmp_path):
    source = write_run(tmp_path/'results', 'spin')
    path = source/'timeseries_spin.csv'
    path.write_text(path.read_text(encoding='utf-8').replace('0.002,0.1', '0.002,nan'), encoding='utf-8')
    with pytest.raises(InvalidBundle) as error:
        read_bundle(source, tmp_path/'store')
    assert error.value.code == 'invalid_number'


@pytest.mark.parametrize(('content', 'code'), [
    (None, 'missing_file'),
    (','.join(TS_FIELDS)+'\n', 'empty_csv'),
    ('x,t\n0,0\n', 'csv_columns'),
])
def test_isaac_rejects_missing_or_invalid_required_trajectory(tmp_path, content, code):
    source = write_run(tmp_path/'results')
    path = source/'timeseries.csv'
    if content is None:
        path.unlink()
    else:
        path.write_text(content, encoding='utf-8')
    with pytest.raises(InvalidBundle) as error:
        read_bundle(source, tmp_path/'store')
    assert error.value.code == code


def test_isaac_writer_selftest_shape_warns_about_optional_misalignment(tmp_path):
    source = write_run(tmp_path/'results', test='incline')
    path = source/'timeseries_incline.csv'
    lines = path.read_text(encoding='utf-8').splitlines()
    path.write_text('\n'.join(lines[:2])+'\n', encoding='utf-8')
    result = read_bundle(source, tmp_path/'store')
    assert any('timeseries_alignment' in warning for warning in result.warnings)
    assert (result.path/path.name).read_bytes() == path.read_bytes()


def test_isaac_stopped_runs_accept_headers_without_observations(tmp_path):
    source = write_run(tmp_path/'results', status='not_applicable')
    store = tmp_path/'store'
    assert read_bundle(source, store).status == 'not_applicable'
    with (source/'timeseries.csv').open('a', newline='', encoding='utf-8') as stream:
        csv.writer(stream).writerow([0]*len(TS_FIELDS))
    with pytest.raises(InvalidBundle) as error:
        read_bundle(source, store)
    assert error.value.code == 'unexpected_trajectory'


def test_mujoco_bundle_keeps_existing_profile_identity_and_config(bundle, tmp_path):
    result = read_bundle(bundle, tmp_path/'store')
    assert result.profile == 'incline-env-v3-adapter-1'
    assert result.source_id == result.meta['run_id']
    assert (result.simulator, result.engine_version, result.repeat_index) == ('MuJoCo', '3.17.0', None)
    assert result.config['timestep'] == .002 and 'mujoco' not in result.config
