"""Read collision geometry, mass properties and friction from a SimReady USD.

Everything is expressed in one frame: the USD world frame converted to metres and Z-up. The
exported body sits at the origin at rest, so this frame is also the MJCF body frame.
"""
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh
from pxr import Gf, Usd, UsdGeom, UsdPhysics, UsdShade

# SimReady packages switch simulator-specific physics with these variant sets on the root prim.
# The PhysX variant carries the authored collision intent (sdf / convexDecomposition / ...).
PHYSX_VARIANTS = {'PhysX': 'Enabled', 'MuJoCo': 'Disabled'}


@dataclass
class Collider:
    path: str
    mesh: trimesh.Trimesh
    approximation: str | None
    friction: float | None
    material: str | None


def open_stage(usd, variants=PHYSX_VARIANTS):
    stage = Usd.Stage.Open(str(usd))
    for prim in stage.GetPseudoRoot().GetChildren():
        sets = prim.GetVariantSets()
        for name, value in variants.items():
            if sets.HasVariantSet(name) and value in sets.GetVariantSet(name).GetVariantNames():
                sets.GetVariantSet(name).SetVariantSelection(value)
    stage.Load()
    return stage


def stage_correction(stage):
    """Matrix from stage units/up-axis to metres and Z-up."""
    scale = UsdGeom.GetStageMetersPerUnit(stage) or 1.0
    m = Gf.Matrix4d().SetScale(Gf.Vec3d(scale))
    if UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.y:
        m = m * Gf.Matrix4d().SetRotate(Gf.Rotation(Gf.Vec3d(1, 0, 0), 90))
    return m


def to_body(stage, prim):
    return UsdGeom.XformCache().GetLocalToWorldTransform(prim) * stage_correction(stage)


def _triangles(mesh_prim):
    mesh = UsdGeom.Mesh(mesh_prim)
    counts = mesh.GetFaceVertexCountsAttr().Get()
    indices = mesh.GetFaceVertexIndicesAttr().Get()
    faces, k = [], 0
    for n in counts:
        face = indices[k:k + n]
        k += n
        faces.extend([face[0], face[j], face[j + 1]] for j in range(1, n - 1))
    return np.asarray(faces, dtype=np.int64)


def _friction(prim):
    for candidate in [prim, *iter_ancestors(prim)]:
        bound = UsdShade.MaterialBindingAPI(candidate).GetDirectBinding(materialPurpose='physics').GetMaterial()
        if bound and bound.GetPrim().HasAPI(UsdPhysics.MaterialAPI):
            value = UsdPhysics.MaterialAPI(bound.GetPrim()).GetDynamicFrictionAttr().Get()
            return (float(value) if value is not None else None), str(bound.GetPath())
    return None, None


def iter_ancestors(prim):
    parent = prim.GetParent()
    while parent and not parent.IsPseudoRoot():
        yield parent
        parent = parent.GetParent()


def colliders(stage):
    found = []
    for prim in Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()):
        if not (prim.IsA(UsdGeom.Mesh) and prim.HasAPI(UsdPhysics.CollisionAPI)):
            continue
        points = np.asarray(UsdGeom.Mesh(prim).GetPointsAttr().Get(), dtype=float)
        xf = to_body(stage, prim)
        world = np.asarray([list(xf.Transform(Gf.Vec3d(*p))) for p in points])
        approximation = UsdPhysics.MeshCollisionAPI(prim).GetApproximationAttr().Get() if prim.HasAPI(UsdPhysics.MeshCollisionAPI) else None
        friction, material = _friction(prim)
        found.append(Collider(str(prim.GetPath()), trimesh.Trimesh(world, _triangles(prim), process=False),
                              str(approximation) if approximation else None, friction, material))
    return found


def compose(frame, axes):
    """Principal axes given in a prim frame, re-expressed in the body frame (MuJoCo wxyz convention)."""
    rotation = Gf.Rotation(axes) * Gf.Rotation(frame)  # Gf applies the left rotation first
    quat = rotation.GetQuat().GetNormalized()
    return quat


def _authored_mass(prim):
    if prim.HasAPI(UsdPhysics.MassAPI):
        api = UsdPhysics.MassAPI(prim)
        if api.GetMassAttr().Get():
            return api
    return None


def mass_properties(stage):
    """Authored mass properties in the body frame, or None if nothing authors a mass.

    USD Physics gives mass properties on the rigid body precedence over those on its colliders.
    Center of mass and principal axes are moved from their prim's local frame into the body frame
    with the same transform as the collision mesh; skipping this misplaces them on rotated prims.
    """
    prims = list(Usd.PrimRange.Stage(stage, Usd.TraverseInstanceProxies()))
    candidates = [(p, 'rigid body') for p in prims if p.HasAPI(UsdPhysics.RigidBodyAPI)]
    candidates += [(p, 'collider') for p in prims if p.HasAPI(UsdPhysics.CollisionAPI)]
    for prim, level in candidates:
        api = _authored_mass(prim)
        if api is None:
            continue
        xf = to_body(stage, prim)
        scale = UsdGeom.GetStageMetersPerUnit(stage) or 1.0
        kg = UsdPhysics.GetStageKilogramsPerUnit(stage) or 1.0
        com = api.GetCenterOfMassAttr().Get() or Gf.Vec3f(0)
        axes = api.GetPrincipalAxesAttr().Get() or Gf.Quatf(1, 0, 0, 0)
        axes = Gf.Quatd(axes.GetReal(), Gf.Vec3d(*map(float, axes.GetImaginary())))
        quat = compose(xf.RemoveScaleShear().ExtractRotationQuat(), axes)
        diagonal = api.GetDiagonalInertiaAttr().Get()
        return {'source_prim': str(prim.GetPath()), 'source_level': level,
                'mass_kg': float(api.GetMassAttr().Get()) * kg,
                'center_of_mass_m': [float(c) for c in xf.Transform(Gf.Vec3d(*map(float, com)))],
                'principal_axes_wxyz': [float(quat.GetReal()), *map(float, quat.GetImaginary())],
                'inertia_diagonal_kg_m2': [float(c) * kg * scale ** 2 for c in diagonal] if diagonal else None,
                'recomputed': False}
    return None


def main_usd(asset_dir):
    matches = sorted(Path(asset_dir).glob('simready_usd/*.usd')) or sorted(Path(asset_dir).glob('*.usd'))
    if not matches:
        raise FileNotFoundError(f'No USD entry file in {asset_dir}')
    return matches[0]
