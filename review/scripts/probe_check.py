"""Reproduce a shared probe bundle without changing or redistributing its source.

Two source layouts are supported and detected automatically:

- ``probe_env``: ``assets/probe_samples/<asset>/`` + ``common/config.py`` and
  ``tests.probe.run(asset_dir, cfg, seed, condition, materials=..., out_root=..., video=...)``.
- ``probe_kit``: ``assets/<asset>/`` + ``run_probe.py`` + ``common/load_asset.py``
  (the original 2026-11-17 probe kit). Each case runs the kit's own ``run_probe.py``
  in a subprocess so its writer, folder names and video rules stay unchanged.
"""
import argparse
import csv
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
import unicodedata

ASSETS = ('mug_cad', 'bowl_cad', 'solid_cyl')
CONDITIONS = ('decomposed', 'single_hull')
# Local environments and caches inside a shared source folder are not part of the source.
SKIP_PARTS = {'__pycache__', '.git', 'results'}


def _skipped(rel_parts):
    return any(p in SKIP_PARTS or p.startswith('.venv') or p == 'venv' for p in rel_parts)


def hashes(root):
    out = {}
    for p in sorted(root.rglob('*')):
        rel = p.relative_to(root)
        if p.is_file() and not _skipped(rel.parts) and p.name != '.DS_Store':
            out[rel.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def detect_layout(source):
    """Return (layout, assets_root, material) or raise ValueError with what was missing."""
    if (source/'assets/probe_samples').is_dir() and (source/'common/config.py').is_file():
        return 'probe_env', source/'assets/probe_samples', 'file'
    if (source/'run_probe.py').is_file() and (source/'common/load_asset.py').is_file():
        return 'probe_kit', source/'assets', 'default'
    raise ValueError(
        f'{source}에서 홈 검사 하네스를 찾지 못했습니다. 다음 중 하나여야 합니다.\n'
        '  - probe_env: assets/probe_samples/<에셋>/ 와 common/config.py\n'
        '  - probe_kit: assets/<에셋>/ 와 run_probe.py, common/load_asset.py')


def read_status(run_dir):
    summary = run_dir/'summary.csv'
    if not summary.is_file():
        return 'missing_result'
    with open(summary, newline='') as f:
        row = next(csv.DictReader(f), None)
    return row['status'] if row else 'missing_result'


def run_probe_env(source, output, cases, video):
    sys.path.insert(0, str(source))
    from common.config import load_config, load_materials
    from tests.probe import run
    records = []
    for asset, condition, seed in cases:
        start = time.perf_counter()
        result = run(source/'assets/probe_samples'/asset, load_config('probe'),
                     seed, condition, materials=load_materials(), out_root=output/'results',
                     video=video and seed == 0)
        record = asdict(result)
        record.update(wall_s=time.perf_counter()-start)
        records.append(record)
        yield record, result.status


def run_probe_kit(source, output, cases, video, material):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    for asset, condition, seed in cases:
        start = time.perf_counter()
        cmd = [sys.executable, str(source/'run_probe.py'), str(source/'assets'/asset),
               '--conditions', condition, '--seeds', str(seed), '--material', material,
               '--out', str(output/'results')]
        if not (video and seed == 0):
            cmd.append('--no-video')
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
        run_dir = output/'results/probe'/asset/f'{material}_{condition}_seed{seed}'
        status = read_status(run_dir) if proc.returncode == 0 else 'error'
        record = {'asset': asset, 'condition': condition, 'seed': seed, 'status': status,
                  'returncode': proc.returncode, 'wall_s': time.perf_counter()-start,
                  'stdout': proc.stdout.strip()[-2000:], 'stderr': proc.stderr.strip()[-2000:]}
        yield record, status


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True,
                        help='압축을 푼 probe_env 또는 probe_kit 폴더')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seeds', type=int, default=1)
    parser.add_argument('--video', action='store_true')
    args = parser.parse_args()
    if not 1 <= args.seeds <= 10:
        parser.error('--seeds는 1~10입니다.')
    source = args.source.expanduser().resolve()
    if not source.is_dir():
        parser.error(f'--source 폴더가 없습니다: {source}')
    try:
        layout, assets_root, material = detect_layout(source)
    except ValueError as e:
        parser.error(str(e))
    output = Path(unicodedata.normalize('NFC', str(args.output.expanduser().absolute()))).resolve()
    if output.is_relative_to(source):
        parser.error('원본 밖의 새 출력 폴더를 사용해주세요.')
    before = hashes(source)
    output.mkdir(parents=True, exist_ok=False)
    cases = [(asset, condition, seed) for asset in ASSETS for condition in CONDITIONS
             for seed in range(args.seeds)]
    expected = []
    for asset, condition, seed in cases:
        cavity = json.loads((assets_root/asset/'meta_asset.json').read_text()).get('cavity')
        expected.append({'path': f'probe/{asset}/{material}_{condition}_seed{seed}',
                         'asset_id': asset, 'test': 'probe', 'condition': condition, 'seed': seed,
                         'required_artifacts': ['clip_visual.mp4', 'clip_collision.mp4']
                         if args.video and seed == 0 and cavity is not None else []})
    # Persist the complete plan before invoking the harness, so a crashed or
    # missing run remains visible to audit rather than disappearing from the plan.
    (output/'expected.json').write_text(json.dumps({'schema_version': 1, 'runs': expected}, ensure_ascii=False, indent=2)+'\n')
    sys.dont_write_bytecode = True
    records = []
    previous = Path.cwd()
    try:
        # env_meta() must not claim this review repository is the shared harness commit.
        with tempfile.TemporaryDirectory(prefix='simasset-probe-cwd-') as neutral:
            os.chdir(neutral)
            runner = (run_probe_env(source, output, cases, args.video) if layout == 'probe_env'
                      else run_probe_kit(source, output, cases, args.video, material))
            for (asset, condition, seed), (record, status) in zip(cases, runner):
                records.append(record)
                print(json.dumps({'asset': asset, 'condition': condition, 'seed': seed,
                                  'status': status, 'wall_s': record['wall_s']}, ensure_ascii=False), flush=True)
                if status == 'error' and record.get('stderr'):
                    print(record['stderr'], file=sys.stderr, flush=True)
    finally:
        os.chdir(previous)
    # run_probe.py also writes a combined file; it is not a run folder.
    (output/'results/probe/summary_all.csv').unlink(missing_ok=True)
    import mujoco
    assert hashes(source) == before, 'shared source was changed'
    report = {'checked_at': datetime.now(timezone.utc).isoformat(), 'origin': 'local_reproduction',
              'layout': layout,
              'environment': {'mujoco': mujoco.__version__, 'python': platform.python_version(),
                              'os': platform.platform()}, 'source_files': before, 'source_unchanged': True,
              'records': records, 'note': '공유 코드의 샘플 재현이며 팀 50개 에셋 결과가 아닙니다.'}
    # Summary metrics may contain NaN. Source CSV retains it; report uses null.
    def clean(v):
        import math
        if isinstance(v, float) and not math.isfinite(v): return None
        if isinstance(v, dict): return {k: clean(x) for k, x in v.items()}
        if isinstance(v, list): return [clean(x) for x in v]
        return v
    (output/'reproduction.json').write_text(json.dumps(clean(report), ensure_ascii=False, indent=2, allow_nan=False)+'\n')
    if layout == 'probe_kit':
        print('주의: probe_kit(2026-11-17) 출력은 에셋 해시 12자리, 지표 이름(*_pct, probe_applicable)이 '
              '결과 검토 도구의 홈 검사 명세와 달라 audit·import를 통과하지 않습니다. '
              '버전 간 수치 비교에는 쓸 수 있고, 검토 화면에 올리려면 probe_env로 실행하세요.', file=sys.stderr)


if __name__ == '__main__':
    main()
