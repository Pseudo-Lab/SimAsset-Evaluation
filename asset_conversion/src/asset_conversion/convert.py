"""Build protocol v4 section 4 MJCF from a SimReady asset and check it in MuJoCo 3.17."""
import hashlib
import importlib.metadata
import json
import platform
from pathlib import Path
from xml.sax.saxutils import quoteattr

import coacd
import mujoco
import numpy as np
import trimesh
from scipy.spatial import ConvexHull, QhullError

from asset_conversion import simready

DEFAULT_THRESHOLD = 0.03
COACD_DEFAULTS = {'max_convex_hull': -1, 'preprocess_mode': 'auto', 'preprocess_resolution': 50, 'resolution': 2000,
                  'mcts_nodes': 20, 'mcts_iterations': 150, 'mcts_max_depth': 3, 'pca': False, 'merge': True,
                  'decimate': False, 'max_ch_vertex': 256, 'extrude': False, 'extrude_margin': 0.01, 'apx_mode': 'ch'}
TOLERANCE = 1e-6


def decompose(mesh, threshold, seed):
    """Convex pieces approximating a (possibly concave, open) collision mesh."""
    parts = coacd.run_coacd(coacd.Mesh(np.asarray(mesh.vertices, np.float64), np.asarray(mesh.faces, np.int32)),
                            threshold=threshold, seed=seed, **COACD_DEFAULTS)
    pieces = []
    for vertices, faces in parts:
        piece = trimesh.Trimesh(np.asarray(vertices), np.asarray(faces), process=True)
        # MuJoCo rejects flat or degenerate hulls; such slivers carry no collision volume.
        if len(piece.vertices) >= 4 and piece.convex_hull.volume > 0:
            pieces.append(piece.convex_hull)
    return pieces


def _fmt(values):
    return ' '.join(f'{v:.12g}' for v in values)


def write_mjcf(name, pieces, visual, mass, friction, out_dir):
    meshes = out_dir / 'meshes'
    meshes.mkdir(parents=True, exist_ok=True)
    assets, geoms = [], []
    friction_attr = f' friction="{friction:.9g} 0.005 0.0001"' if friction is not None else ''
    for i, piece in enumerate(pieces):
        piece.export(meshes / f'collision_{i:03d}.obj')
        assets.append(f'    <mesh name="collision_{i:03d}" file="collision_{i:03d}.obj"/>')
        # Contact parameters other than friction are overridden by the test loader (protocol 3, 4).
        geoms.append(f'      <geom name="collision_{i:03d}" type="mesh" mesh="collision_{i:03d}" group="3" contype="1" conaffinity="1"{friction_attr}/>')
    visual.export(meshes / 'visual.obj')
    assets.append('    <mesh name="visual" file="visual.obj"/>')
    inertial = ''
    if mass:
        inertial = (f'      <inertial pos="{_fmt(mass["center_of_mass_m"])}" quat="{_fmt(mass["principal_axes_wxyz"])}" '
                    f'mass="{mass["mass_kg"]:.12g}" diaginertia="{_fmt(mass["inertia_diagonal_kg_m2"])}"/>\n')
    xml = (f'<mujoco model={quoteattr(name)}>\n'
           '  <compiler angle="radian" inertiafromgeom="false" meshdir="meshes"/>\n'
           '  <asset>\n' + '\n'.join(assets) + '\n  </asset>\n'
           f'  <worldbody>\n    <body name={quoteattr(name)}>\n      <freejoint name={quoteattr(name + "_free")}/>\n'
           + inertial + '\n'.join(geoms) + '\n'
           '      <geom name="visual" type="mesh" mesh="visual" group="1" contype="0" conaffinity="0"/>\n'
           '    </body>\n  </worldbody>\n</mujoco>\n')
    path = out_dir / f'{name}.xml'
    path.write_text(xml, encoding='utf-8')
    return path


def com_inside(pieces, com):
    points = np.concatenate([p.vertices for p in pieces])
    try:
        hull = ConvexHull(points)
    except QhullError:
        return False
    return bool(np.all(hull.equations[:, :3] @ np.asarray(com) + hull.equations[:, 3] <= TOLERANCE))


def check(xml, name, pieces, mass):
    """Checks that must pass before an MJCF is shared; any False means do not deliver it."""
    if not mass:
        return {'missing_inertial': True, 'mj317_load': 'skipped: no authored mass (protocol 4: missing_inertial)'}
    model = mujoco.MjModel.from_xml_path(str(xml))
    body = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
    collision = int(np.sum(model.geom_group == 3))
    return {'mj317_load': mujoco.__version__ == '3.17.0',
            'collision_pieces_loaded': collision == len(pieces),
            'mass_matches_source': bool(np.isclose(model.body_mass[body], mass['mass_kg'], rtol=TOLERANCE)),
            'inertia_matches_source': bool(np.allclose(np.sort(model.body_inertia[body]), np.sort(mass['inertia_diagonal_kg_m2']), rtol=TOLERANCE)),
            'center_of_mass_inside_collision_hull': com_inside(pieces, mass['center_of_mass_m'])}


def convert(asset_dir, out_root, threshold=DEFAULT_THRESHOLD, seed=0, source=None):
    asset_dir = Path(asset_dir)
    name = asset_dir.name
    usd = simready.main_usd(asset_dir)
    stage = simready.open_stage(usd)
    found = simready.colliders(stage)
    if not found:
        raise ValueError(f'{name}: no collision mesh under the PhysX variant')
    out_dir = Path(out_root) / name
    pieces = [p for c in found for p in decompose(c.mesh, threshold, seed)]
    mass = simready.mass_properties(stage)
    friction = next((c.friction for c in found if c.friction is not None), None)
    visual = trimesh.util.concatenate([c.mesh for c in found])
    xml = write_mjcf(name, pieces, visual, mass, friction, out_dir)
    checks = check(xml, name, pieces, mass)
    meta = {
        'asset': name,
        'source': {**(source or {}), 'usd': str(usd.relative_to(asset_dir)), 'usd_sha256': hashlib.sha256(usd.read_bytes()).hexdigest()},
        'collision_source': [{'prim': c.path, 'physx_approximation': c.approximation, 'vertices': len(c.mesh.vertices),
                              'friction_material': c.material} for c in found],
        'decomposition': {'reason': 'The authored PhysX collision is concave (sdf/mesh); MuJoCo collides with the convex '
                                    'hull of each mesh, so the shape is approximated by convex pieces (protocol 4).',
                          'tool': 'coacd', 'version': importlib.metadata.version('coacd'), 'threshold': threshold,
                          'seed': seed, 'parameters': COACD_DEFAULTS, 'pieces': len(pieces)},
        'mass': mass or {'missing_inertial': True, 'recomputed': False},
        'friction': {'sliding': friction, 'source': 'USD physics material dynamicFriction' if friction is not None else 'not authored'},
        'frame': 'metres, Z-up; MJCF body frame = USD world frame at rest',
        'environment': {'os': platform.platform(), 'python': platform.python_version(), 'mujoco': mujoco.__version__,
                        'usd_core': importlib.metadata.version('usd-core')},
        'checks': checks,
    }
    (out_dir / 'meta.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return meta
