"""Read engine identities without changing the producer's original metadata."""
from pathlib import PurePosixPath
import unicodedata

from .bundle import fail


def check_batch_path(bundle, source):
    """A detached run is portable. When a writer path is present it must agree."""
    path = unicodedata.normalize('NFC', str(source).removeprefix('upload:').replace('\\', '/'))
    parts = PurePosixPath(path).parts
    if bundle.profile.startswith('isaac-extra-'):
        # The writer does not stamp a batch. Namespace identifies it on import.
        written = len(parts) >= 3 and (parts[-3] in ('joint', 'drop', 'settle', 'incline', 'spin') or '_seed' in parts[-1])
        if written or str(source).startswith('upload:') or 'results' in parts[-5:]:
            if tuple(parts[-3:]) != PurePosixPath(bundle.source_id).parts or '..' in parts:
                fail('batch_path_mismatch', '추가 검사 경로의 검사·에셋·조건·시드가 결과와 다릅니다.')
        return
    if bundle.simulator != 'Isaac Sim':
        return
    # The remote importer uploads paths relative to the evidence directory.
    # Ignore unrelated local parent folders, including the checkout name.
    from_results = len(parts) >= 5 and parts[-5] == 'results'
    if not from_results and not (len(parts) >= 4 and parts[-4].startswith('isaac_sim-')):
        return
    expected = (bundle.meta['batch'], bundle.test, bundle.asset_id,
                f"{bundle.config['material']}_{bundle.condition}_seed{bundle.seed}")
    if parts[-4:] != tuple(unicodedata.normalize('NFC', p) for p in expected):
        fail('batch_path_mismatch', 'Isaac Sim 묶음·검사·에셋·실행 폴더가 파일 내용과 다릅니다.')


def extra_context(kind, status):
    return dict(extra_kind=kind, video_status=status, replay_kind='parts' if kind == 'parts' else 'soft')


def run_context(simulator, meta, repeat_index, profile=''):
    if profile.startswith('isaac-extra-'):
        return dict(engine='ovphysx-cpu' if simulator == 'ovphysx-cpu' else 'isaac_sim',
                    engine_variant=None, repeat=repeat_index, batch=None,
                    physics_dt=(meta.get('soft_diagnostics') or {}).get('physics_dt_s'),
                    **extra_context(meta['kind'], meta.get('video_status')))
    if simulator == 'Isaac Sim':
        return dict(engine='isaac_sim', engine_variant=meta.get('variant'), repeat=repeat_index,
                    batch=meta.get('batch'), physics_dt=meta.get('physics_dt'))
    return dict(engine='mujoco' if simulator == 'MuJoCo' else None,
                engine_variant=None, repeat=repeat_index, batch=None, physics_dt=meta.get('timestep'))
