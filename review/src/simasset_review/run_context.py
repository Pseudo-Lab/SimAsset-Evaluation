"""Read engine identities without changing the producer's original metadata."""
from pathlib import PurePosixPath
import unicodedata

from .bundle import fail


def check_batch_path(bundle, source):
    """A detached run is portable. When a writer path is present it must agree."""
    if bundle.simulator != 'Isaac Sim':
        return
    path = unicodedata.normalize('NFC', str(source).removeprefix('upload:').replace('\\', '/'))
    parts = PurePosixPath(path).parts
    # The remote importer uploads paths relative to the evidence directory.
    # Ignore unrelated local parent folders, including the checkout name.
    from_results = len(parts) >= 5 and parts[-5] == 'results'
    if not from_results and not (len(parts) >= 4 and parts[-4].startswith('isaac_sim-')):
        return
    expected = (bundle.meta['batch'], bundle.test, bundle.asset_id,
                f"{bundle.config['material']}_{bundle.condition}_seed{bundle.seed}")
    if parts[-4:] != tuple(unicodedata.normalize('NFC', p) for p in expected):
        fail('batch_path_mismatch', 'Isaac Sim 묶음·검사·에셋·실행 폴더가 파일 내용과 다릅니다.')


def run_context(simulator, meta, repeat_index):
    if simulator == 'Isaac Sim':
        return dict(engine='isaac_sim', engine_variant=meta.get('variant'), repeat=repeat_index,
                    batch=meta.get('batch'), physics_dt=meta.get('physics_dt'))
    return dict(engine='mujoco' if simulator == 'MuJoCo' else None,
                engine_variant=None, repeat=repeat_index, batch=None, physics_dt=meta.get('timestep'))
