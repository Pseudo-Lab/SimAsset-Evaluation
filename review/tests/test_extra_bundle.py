"""Writer-shaped, synthetic Isaac extra runs. No engine or team storage required."""
import hashlib
import json
import math
from pathlib import Path
import runpy
import shutil
from uuid import UUID

from fastapi.testclient import TestClient
import numpy as np
import pytest

from simasset_review.api import create_app
from simasset_review.batch import audit, discover
from simasset_review.bundle import InvalidBundle, parse, snapshot
from simasset_review.db import import_bundle
from simasset_review.independent_reviews import evidence_channel, frozen_runs
from simasset_review.run_context import check_batch_path
from test_remote_import import run_tar, tar_of


def make_run(root, kind='parts', unit=None, video='not_requested', diagnostics=True):
    test = 'joint' if unit else 'drop'
    condition = 'rail_high_contact' if unit else 'base'
    folder = root/test/'sample'/f'{condition}_seed0'
    folder.mkdir(parents=True)
    metrics = dict(duration_s=.006, settle_time_s=None, max_floor_penetration_mm=0., final_floor_penetration_mm=0.)
    doc = dict(asset_id='sample', kind=kind, test=test, condition=condition, seed=0, usd_sha256='a'*64,
               status='ok' if unit else 'unsettled', engine='isaac_sim', engine_version='6.2.0',
               video_frames=int(video == 'frames_ready'), video_fps=60, video_status=video,
               metrics=metrics, joints=[])
    if video.endswith('_failed'):
        doc['video_error'] = 'test failure'
        (folder/'video_error.txt').write_text('test failure')
    if kind == 'parts':
        paths = ['/World/Asset/base', '/World/Asset/moving']
        doc.update(root_part=paths[0], released_world_joints=['world'], joint_state_added=[])
        poses = np.zeros((3, 2, 7))
        poses[:, :, 3] = 1.
        np.savez_compressed(folder/'poses.npz', t=[.002, .004, .006], poses=poses, bodies=paths)
        if unit:
            doc['metrics'] = dict(joint='rail', side='high', contact=True, goal=90., start=0.,
                                  unit=unit, limited=True, final=45., miss=45., miss_pct=50.,
                                  over_limit=0., max_gap_mm=0., max_twist_deg=0.)
        else:
            metrics.update(root_tilt_deg=10., start_jump_part='moving', start_jump_mm=.2,
                           loose_part_shift_mm={'moving': 12.})
    else:
        doc['material'] = dict(youngs_pa=100000., poisson=.3, density=100., friction=.5)
        metrics.update(nodes=4, elements=1, max_stretch_p99_pct=2., max_stretch_pct=3.,
                       max_compress_pct=0., final_stretch_p99_pct=0., start_height_mm=1., final_height_mm=1.)
        if kind == 'surface':
            doc['material']['thickness_m'] = .002
            metrics.update(area_min_change_pct=0., area_max_change_pct=0., final_area_change_pct=0.)
        else:
            metrics.update(volume_min_change_pct=0., volume_max_change_pct=0., final_volume_change_pct=0.,
                           max_inverted_elements=0)
        nodes = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.], [0., 0., 1.]])
        np.savez_compressed(folder/'nodes.npz', nodes=[nodes], rest=nodes, fps=60,
                            elements=[[0, 1, 2]] if kind == 'surface' else [[0, 1, 2, 3]])
        if diagnostics:
            doc['soft_diagnostics'] = dict(file='soft_steps.csv', physics_dt_s=.002, samples=3,
                                           limit_mm_s=2., hold_s=.2, longest_below_limit_s=.002,
                                           final_below_limit_s=.002, min_node_z_mm=0., final_min_node_z_mm=0.)
            (folder/'soft_steps.csv').write_text('time_s,node_speed_rms_mm_s,lowest_node_z_mm,below_limit_s\n'
                                                '0.002,,0,0\n0.004,0,0,0\n0.006,0,0,0.002\n')
    (folder/'result.json').write_text(json.dumps(doc))
    return folder


def edit(folder, **changes):
    file = folder/'result.json'
    file.write_text(json.dumps(json.loads(file.read_text()) | changes))


@pytest.mark.parametrize('unit,si,value', [('mm', 'm', .045), ('deg', 'rad', math.pi / 4)])
def test_joint_units_are_separate_protocols(tmp_path, unit, si, value):
    source = make_run(tmp_path, unit=unit)
    run = parse(*snapshot(source, tmp_path/'store'))
    assert run.profile == f'isaac-extra-v1-parts-{unit}' and run.summary_stamp == {}
    assert run.source_id == 'joint/sample/rail_high_contact_seed0'
    assert run.config['contact'] is True and run.config['released_world_joints'] == ['world']
    assert run.meta == json.loads((source/'result.json').read_text())
    goal = next(m for m in run.metrics if m['name'] == 'miss')
    assert (goal['raw_unit'], goal['unit'], goal['value']) == (unit, si, value)
    check_batch_path(run, 'upload:results/extra/' + run.source_id)
    with pytest.raises(InvalidBundle, match='경로'):
        check_batch_path(run, 'upload:results/extra/joint/sample/rail_low_seed0')


def test_discovery_identity_and_physics_failure(tmp_path):
    source = make_run(tmp_path/'a')
    relative = source.relative_to(tmp_path/'a')
    same = shutil.copytree(source, tmp_path/'b'/relative)
    changed = shutil.copytree(source, tmp_path/'c'/relative)
    (changed/'extra.txt').write_text('different')
    error = tmp_path/'d'/'drop'/'another'/'base_seed0'
    error.mkdir(parents=True)
    (error/'error.txt').write_text('physics failed')
    (tmp_path/'summary_all.csv').write_text('not a run')
    remote = runpy.run_path(str(Path(__file__).parents[2]/'.devcontainer/docker/storage/import_remote.py'))
    assert discover([tmp_path], True) == remote['run_folders'](tmp_path) == [source, same, changed, error]
    result = audit(tmp_path)
    assert result['valid_count'] == 1 and result['source_status_counts'] == {'unsettled': 1}
    assert result['issue_counts'] == {'duplicate_run': 1, 'conflicting_run': 1, 'physics_error': 1}


@pytest.mark.parametrize('status', ['pending', 'not_requested', 'frames_ready', 'bake_failed', 'render_failed'])
def test_missing_video_does_not_turn_unsettled_into_a_physics_error(tmp_path, status):
    source = make_run(tmp_path, 'volume', video=status)
    if status == 'bake_failed':
        (source/'nodes.npz').unlink()
    result = audit(source)
    assert result['valid_count'] == 1 and result['source_status_counts'] == {'unsettled': 1}
    row = result['records'][0]
    assert row['video_status'] == status and row['physics_dt'] == .002 and row['replay_kind'] == 'soft'
    assert not row['derived_pose_replay']
    (source/'clip_visual.mp4').write_bytes(b'broken or stale')
    assert audit(source)['issue_counts'] == {'invalid_video': 1}


def test_legacy_and_diagnostics_are_distinct(tmp_path):
    source = make_run(tmp_path, 'surface', diagnostics=False)
    run = parse(*snapshot(source, tmp_path/'store'))
    assert 'soft_diagnostics' not in run.meta and 'physics_dt_s' not in run.config
    assert not next(m['valid'] for m in run.metrics if m['name'] == 'settle_time_s')
    (source/'soft_steps.csv').write_text('stale')
    assert audit(source)['issue_counts'] == {'missing_file': 1}


@pytest.mark.parametrize('old,new,code', [
    ('0.002,,', '0.002,0,', 'invalid_metadata'), ('0.006,', '0.004,', 'time_order'),
    ('0.006,0,', '0.006,nan,', 'invalid_number'), ('0.006,0,', '0.006,20,', 'timeseries_alignment')])
def test_diagnostic_validation(tmp_path, old, new, code):
    source = make_run(tmp_path, 'surface')
    steps = source/'soft_steps.csv'
    steps.write_text(steps.read_text().replace(old, new))
    assert audit(source)['issue_counts'] == {code: 1}


def test_npz_guards_and_failed_last_pose(tmp_path):
    source = make_run(tmp_path)
    edit(source, root_part='/wrong')
    assert audit(source)['issue_counts'] == {'invalid_npz': 1}
    edit(source, root_part='/World/Asset/base')
    with np.load(source/'poses.npz') as z:
        values = dict(z)
    values['poses'][-1, 1, 0] = np.nan
    np.savez(source/'poses.npz', **values)
    assert audit(source)['issue_counts'] == {'invalid_npz': 1}
    edit(source, status='diverged')
    assert audit(source)['source_status_counts'] == {'diverged': 1}
    values['bodies'] = np.array(['base', 'moving'], dtype=object)
    np.savez(source/'poses.npz', **values)
    assert audit(source)['issue_counts'] == {'invalid_npz': 1}
    (source/'meta.json').write_text('{}')
    assert audit(source)['issue_counts'] == {'mixed_run': 1}


def test_invalid_element_index(tmp_path):
    source = make_run(tmp_path, 'volume')
    with np.load(source/'nodes.npz') as z:
        values = dict(z)
    values['elements'][0, 3] = 4
    np.savez(source/'nodes.npz', **values)
    assert audit(source)['issue_counts'] == {'invalid_npz': 1}


def test_soft_api_and_immutable_reimport(tmp_path, database, namespace):
    source = make_run(tmp_path, 'surface', video='render_failed')
    first = import_bundle(database, source, namespace, 'fixture')
    assert first['status'] == 'imported'
    assert import_bundle(database, source, namespace, 'fixture')['status'] == 'duplicate'
    edit(source, status='diverged')
    assert import_bundle(database, source, namespace, 'fixture')['status'] == 'conflict'
    with TestClient(create_app(database)) as client:
        url = '/api/runs/' + first['run_id']
        detail = client.get(url).json()
        assert detail['raw_meta']['status'] == 'unsettled' and detail['video_status'] == 'render_failed'
        assert detail['extra_kind'] == 'surface' and detail['replay_kind'] == 'soft'
        assert not client.get(url+'/cohort').json()['scope']['complete']
        assert not client.get(url+'/series').json()['points']
        points = client.get(url+'/series?channel=soft').json()['points']
        assert [p['node_speed_rms_mm_s'] for p in points] == [None, 0., 0.]
        assert points[-1]['t'] == .006 and points[-1]['below_limit_s'] == .002
    with database.connect() as conn:
        run, = frozen_runs(conn, UUID(detail['variant_id']), [namespace], [UUID(first['run_id'])])
        file = next(a for a in run['artifacts'] if a['filename'] == 'soft_steps.csv')
        assert evidence_channel(run, file) == 'soft'
        assert evidence_channel({'test_type':'drop'}, file) is None


def reference_tar(source, rel, mutate=lambda x: None):
    files = [{'path': f'{rel}/{p.name}', 'bytes': p.stat().st_size,
              'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(source.iterdir())]
    ref = dict(schema_version=1, source=rel, files=files)
    mutate(ref)
    return tar_of([('result.json', (source/'result.json').read_bytes()),
                   ('extra_manifest.json', json.dumps(ref).encode())])


def test_joint_remote_upload_validates_references_and_preserves_rows(tmp_path, database, namespace):
    namespace = 'isaac_extra-' + namespace
    source = make_run(tmp_path/'results'/namespace, unit='deg')
    params = dict(namespace=namespace, origin='local_reproduction')
    rel = source.relative_to(tmp_path).as_posix()
    with TestClient(create_app(database)) as client:
        def send(name, data=None):
            return client.post('/api/imports', params=dict(params, source=name),
                               content=data or reference_tar(source, name)).json()

        assert send(rel, run_tar(source))['code'] == 'invalid_extra_manifest'
        assert send(rel.replace('seed0', 'seed1'))['code'] == 'batch_path_mismatch'
        assert send('other')['code'] == 'invalid_extra_manifest'
        for mutate in [
            lambda ref: ref.update(source='results/wrong'),
            lambda ref: ref['files'][0].update(path=rel+'/../poses.npz'),
            lambda ref: ref['files'][-1].update(sha256='0'*64),
            lambda ref: ref['files'].append(ref['files'][0]),
        ]:
            assert send(rel, reference_tar(source, rel, mutate))['code'] == 'invalid_extra_manifest'
        assert send(rel)['status'] == 'imported'
        assert send(rel)['status'] == 'duplicate'
        (source/'poses.npz').write_bytes(b'new content')
        assert send(rel)['status'] == 'conflict'
        rows = client.get('/api/runs', params={'test':'joint', 'asset':'sample'}).json()
        row, = [r for r in rows if r['source_namespace'] == namespace]
        assert row['extra_kind'] == 'parts' and row['video_status'] == 'not_requested'
        assert row['protocol_version'] == 'isaac-extra-v1-parts-deg'
        detail = client.get('/api/runs/'+row['run_id']).json()
        assert {a['filename'] for a in detail['artifacts']} == {'result.json', 'extra_manifest.json'}
        assert detail['config']['extra_manifest']['files'][0]['path'] == rel+'/poses.npz'


def test_remote_soft_diagnostics_are_references_not_local_traces(tmp_path, database, namespace):
    namespace = 'isaac_extra-' + namespace
    root = tmp_path/'results'/namespace/'sample'
    run = make_run(root, 'surface')
    rel = run.relative_to(tmp_path).as_posix()
    params = dict(source=rel, namespace=namespace, origin='local_reproduction')
    with TestClient(create_app(database)) as client:
        result = client.post('/api/imports', params=params, content=reference_tar(run, rel)).json()
        assert result['status'] == 'imported'
        detail = client.get('/api/runs/'+result['run_id']).json()
        assert detail['physics_dt'] == .002
        assert {a['filename'] for a in detail['artifacts']} == {'result.json', 'extra_manifest.json'}
        assert client.get('/api/runs/'+result['run_id']+'/series?channel=soft').json()['points'] == []
        assert any(f['path'] == rel+'/soft_steps.csv' for f in detail['config']['extra_manifest']['files'])


def test_metric_scope_separates_extra_types_units_and_conditions(tmp_path, database, namespace, bundle):
    from simasset_review.db import initialize
    from test_isaac_bundle import write_run

    legacy = write_run(tmp_path/'legacy')
    old = [import_bundle(database, folder, namespace, 'fixture')['run_id'] for folder in (bundle, legacy)]

    def scopes(ids):
        with database.connect() as conn:
            rows = conn.execute('''SELECT DISTINCT run_id::text, comparison_scope, common_hash
                FROM v_run_metrics WHERE run_id=ANY(%s::uuid[])''', (ids,)).fetchall()
            return {row['run_id']: (row['comparison_scope'], row['common_hash']) for row in rows}

    before = scopes(old)
    assert before[old[0]] == ('미기록', None) and before[old[1]][1] == 'd567b2b5'
    ids = []
    for i, (kind, unit) in enumerate([('parts', 'mm'), ('parts', 'deg'), ('parts', None),
                                      ('surface', None), ('volume', None), ('volume', None)]):
        source = make_run(tmp_path/str(i), kind, unit)
        asset = f'sample{i}'
        condition = 'tilt30' if i == 5 else source.name.removesuffix('_seed0')
        edit(source, asset_id=asset, condition=condition)
        target = source.parents[1]/asset/f'{condition}_seed0'
        target.parent.mkdir()
        source.rename(target)
        ids.append(import_bundle(database, target, namespace, 'fixture')['run_id'])
    initialize(database)
    result = scopes(ids)
    assert len(result) == len({scope for scope, _ in result.values()}) == 6
    assert all(stamp is None for _, stamp in result.values())
    assert 'parts-mm' in result[ids[0]][0] and 'parts-deg' in result[ids[1]][0]
    assert scopes(old) == before
