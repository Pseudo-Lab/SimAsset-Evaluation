"""Conversion checks on small synthetic SimReady-like USD stages."""
import json

import mujoco
import numpy as np
import trimesh
from pxr import Gf, Usd, UsdGeom, UsdPhysics

from asset_conversion import cli, simready
from asset_conversion.convert import com_inside, convert, decompose


def cube(half, center):
    return trimesh.creation.box(extents=[2 * half] * 3).apply_translation(center)


def make_asset(tmp_path, name='box', rotate_x=0.0, body_mass=None, collider_mass=None, axes=None):
    """Rigid body prim (optionally rotated) with one cube collider centred 0.1 m below its origin."""
    path = tmp_path / name / 'simready_usd' / f'{name}.usd'
    path.parent.mkdir(parents=True)
    stage = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageUpAxis(stage, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(stage, 1.0)
    body = UsdGeom.Xform.Define(stage, '/Root/obj')
    body.AddRotateXOp().Set(rotate_x)
    UsdPhysics.RigidBodyAPI.Apply(body.GetPrim())
    mesh = UsdGeom.Mesh.Define(stage, '/Root/obj/mesh')
    box = cube(0.1, (0, 0, -0.1))
    mesh.CreatePointsAttr([Gf.Vec3f(*map(float, p)) for p in box.vertices])
    mesh.CreateFaceVertexCountsAttr([3] * len(box.faces))
    mesh.CreateFaceVertexIndicesAttr([int(i) for f in box.faces for i in f])
    UsdPhysics.CollisionAPI.Apply(mesh.GetPrim())
    UsdPhysics.MeshCollisionAPI.Apply(mesh.GetPrim()).CreateApproximationAttr('sdf')
    for prim, values in ((body.GetPrim(), body_mass), (mesh.GetPrim(), collider_mass)):
        if values:
            api = UsdPhysics.MassAPI.Apply(prim)
            api.CreateMassAttr(values['mass'])
            api.CreateCenterOfMassAttr(Gf.Vec3f(*values['com']))
            api.CreateDiagonalInertiaAttr(Gf.Vec3f(0.001, 0.002, 0.003))
            api.CreatePrincipalAxesAttr(axes or Gf.Quatf(1, 0, 0, 0))
    stage.Save()
    return tmp_path / name


def test_rigid_body_mass_wins_and_moves_with_the_mesh(tmp_path):
    # The can bug: a rotated body whose collider also authors mass. Using the collider's value in its
    # local frame put the center of mass 0.18 m away from where the mesh ends up.
    asset = make_asset(tmp_path, rotate_x=180, body_mass={'mass': 2.0, 'com': (0, 0, -0.1)},
                       collider_mass={'mass': 2.0, 'com': (0, 0.05, -0.08)})
    mass = simready.mass_properties(simready.open_stage(simready.main_usd(asset)))
    assert mass['source_level'] == 'rigid body'
    assert np.allclose(mass['center_of_mass_m'], (0, 0, 0.1), atol=1e-6)
    mesh = simready.colliders(simready.open_stage(simready.main_usd(asset)))[0].mesh
    assert np.allclose(mesh.bounds, [[-0.1, -0.1, 0], [0.1, 0.1, 0.2]], atol=1e-6)


def test_principal_axes_are_expressed_in_the_body_frame(tmp_path):
    axes = Gf.Quatf(Gf.Rotation(Gf.Vec3d(1, 0, 0), 90).GetQuat())
    asset = make_asset(tmp_path, rotate_x=0, body_mass={'mass': 1.0, 'com': (0, 0, -0.1)}, axes=axes)
    stage = simready.open_stage(simready.main_usd(asset))
    body = stage.GetPrimAtPath('/Root/obj')
    UsdGeom.Xformable(body).AddRotateZOp().Set(90)
    mass = simready.mass_properties(stage)
    xf = simready.to_body(stage, body)
    for i in range(3):
        expected = xf.TransformDir(Gf.Rotation(Gf.Quatd(axes)).TransformDir(Gf.Vec3d(*np.eye(3)[i])))
        got = np.zeros(3)
        mujoco.mju_rotVecQuat(got, np.eye(3)[i], np.asarray(mass['principal_axes_wxyz']))
        assert np.allclose(got, list(expected), atol=1e-6)


def test_convert_writes_loadable_protocol_mjcf(tmp_path):
    asset = make_asset(tmp_path, rotate_x=180, body_mass={'mass': 2.0, 'com': (0, 0, -0.1)})
    meta = convert(asset, tmp_path / 'out', threshold=0.05)
    assert meta['checks'] == {'mj317_load': True, 'collision_pieces_loaded': True, 'mass_matches_source': True,
                              'inertia_matches_source': True, 'center_of_mass_inside_collision_hull': True}
    xml = (tmp_path / 'out' / 'box' / 'box.xml').read_text(encoding='utf-8')
    assert 'inertiafromgeom="false"' in xml and 'meshdir="meshes"' in xml
    assert 'group="3"' in xml and 'group="1"' in xml and 'solref' not in xml and 'priority' not in xml
    saved = json.loads((tmp_path / 'out' / 'box' / 'meta.json').read_text(encoding='utf-8'))
    assert saved['decomposition']['seed'] == 0 and saved['decomposition']['pieces'] >= 1
    assert saved['collision_source'][0]['physx_approximation'] == 'sdf'


def test_center_of_mass_outside_the_shape_is_caught(tmp_path):
    pieces = decompose(cube(0.1, (0, 0, 0.1)), 0.05, 0)
    assert com_inside(pieces, (0, 0, 0.1)) and not com_inside(pieces, (0, 0, -0.082))


def test_missing_mass_is_reported_not_invented(tmp_path):
    asset = make_asset(tmp_path)
    assert cli.main(['simready', str(asset), '--out', str(tmp_path / 'out'), '--threshold', '0.05']) == 2
    meta = json.loads((tmp_path / 'out' / 'box' / 'meta.json').read_text(encoding='utf-8'))
    assert meta['mass'] == {'missing_inertial': True, 'recomputed': False}
    assert '<inertial' not in (tmp_path / 'out' / 'box' / 'box.xml').read_text(encoding='utf-8')
