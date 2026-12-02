import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from simasset_review.batch import audit


def _load_runner():
    script = Path(__file__).parents[1]/'scripts/probe_check.py'
    spec = importlib.util.spec_from_file_location('probe_runner_check', script)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner


def test_predeclared_plan_survives_first_run_crash(tmp_path, monkeypatch):
    source, output = tmp_path/'source', tmp_path/'output'
    for asset in ('mug_cad', 'bowl_cad', 'solid_cyl'):
        folder = source/'assets/probe_samples'/asset
        folder.mkdir(parents=True)
        (folder/'meta_asset.json').write_text(json.dumps({'cavity': None if asset == 'solid_cyl' else {}}))
    (source/'common').mkdir()
    (source/'common/config.py').write_text('')
    runner = _load_runner()

    def interrupted(*args, **kwargs):
        plan = json.loads((output/'expected.json').read_text())
        assert len(plan['runs']) == 6
        assert len([r for r in plan['runs'] if r['required_artifacts']]) == 4
        raise RuntimeError('simulated interruption before first result')

    monkeypatch.setitem(sys.modules, 'common.config', SimpleNamespace(load_config=lambda _: {}, load_materials=lambda: {}))
    monkeypatch.setitem(sys.modules, 'tests.probe', SimpleNamespace(run=interrupted))
    monkeypatch.setitem(sys.modules, 'mujoco', SimpleNamespace(__version__='test'))
    monkeypatch.setattr(sys, 'argv', ['probe_check', '--source', str(source), '--output', str(output), '--video'])
    monkeypatch.setattr(sys, 'path', sys.path.copy())
    monkeypatch.setattr(sys, 'dont_write_bytecode', sys.dont_write_bytecode)
    original_cwd = Path.cwd()
    with pytest.raises(RuntimeError, match='simulated interruption'):
        runner.main()
    assert Path.cwd() == original_cwd
    result = audit(output/'results', output/'expected.json')
    assert result['expected_count'] == result['invalid_count'] == 6
    assert all(r['code'] == 'missing_result' for r in result['records'])
    assert result['expected_coverage_verified'] is False


def test_unknown_layout_names_both_supported_layouts(tmp_path, monkeypatch, capsys):
    source = tmp_path/'source'
    (source/'assets/mug_cad').mkdir(parents=True)
    runner = _load_runner()
    monkeypatch.setattr(sys, 'argv', ['probe_check', '--source', str(source), '--output', str(tmp_path/'out')])
    with pytest.raises(SystemExit):
        runner.main()
    err = capsys.readouterr().err
    assert 'probe_env' in err and 'probe_kit' in err
    assert not (tmp_path/'out').exists()


FAKE_RUN_PROBE = """
import argparse, os
ap = argparse.ArgumentParser()
ap.add_argument('assets', nargs='+'); ap.add_argument('--conditions', nargs='+')
ap.add_argument('--seeds', nargs='+', type=int); ap.add_argument('--material')
ap.add_argument('--no-video', action='store_true'); ap.add_argument('--out')
a = ap.parse_args()
aid = os.path.basename(os.path.normpath(a.assets[0]))
d = os.path.join(a.out, 'probe', aid, f'{a.material}_{a.conditions[0]}_seed{a.seeds[0]}')
os.makedirs(d, exist_ok=True)
status = 'not_applicable' if aid == 'solid_cyl' else 'ok'
open(os.path.join(d, 'summary.csv'), 'w').write(
    'run_id,asset_id,asset_sha256,test,material,condition,seed,status,metric,value,unit\\n'
    f'r,{aid},x,probe,{a.material},{a.conditions[0]},{a.seeds[0]},{status},probe_pass,1,bool\\n')
open(os.path.join(a.out, 'probe', 'summary_all.csv'), 'w').write('')
open(os.path.join(a.out, 'calls.txt'), 'a').write(f'{aid} {a.conditions[0]} {a.seeds[0]} video={not a.no_video}\\n')
"""


def test_probe_kit_layout_runs_each_case_without_touching_source(tmp_path, monkeypatch, capsys):
    source, output = tmp_path/'probe_kit', tmp_path/'output'
    for asset in ('mug_cad', 'bowl_cad', 'solid_cyl'):
        folder = source/'assets'/asset
        folder.mkdir(parents=True)
        (folder/'meta_asset.json').write_text(json.dumps({'cavity': None if asset == 'solid_cyl' else {}}))
    (source/'common').mkdir()
    (source/'common/load_asset.py').write_text('')
    (source/'run_probe.py').write_text(FAKE_RUN_PROBE)
    (source/'.venv312/lib').mkdir(parents=True)          # local env inside the kit is not hashed
    (source/'.venv312/lib/big.bin').write_bytes(b'x')
    monkeypatch.setitem(sys.modules, 'mujoco', SimpleNamespace(__version__='test'))
    monkeypatch.setattr(sys, 'argv', ['probe_check', '--source', str(source), '--output', str(output), '--video'])
    monkeypatch.setattr(sys, 'dont_write_bytecode', sys.dont_write_bytecode)
    runner = _load_runner()
    assert '.venv312/lib/big.bin' not in runner.hashes(source)
    runner.main()
    plan = json.loads((output/'expected.json').read_text())
    assert [r['path'] for r in plan['runs']][:2] == ['probe/mug_cad/default_decomposed_seed0',
                                                     'probe/mug_cad/default_single_hull_seed0']
    report = json.loads((output/'reproduction.json').read_text())
    assert report['layout'] == 'probe_kit' and report['source_unchanged'] is True
    assert [r['status'] for r in report['records']] == ['ok', 'ok', 'ok', 'ok', 'not_applicable', 'not_applicable']
    calls = (output/'results/calls.txt').read_text().splitlines()
    assert len(calls) == 6 and all(c.endswith('video=True') for c in calls)
    assert not (output/'results/probe/summary_all.csv').exists()
    assert 'audit' in capsys.readouterr().err
