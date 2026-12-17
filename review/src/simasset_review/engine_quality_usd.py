"""Read-only OpenUSD inspection for an already staged asset."""
from collections import Counter
from pathlib import Path


def inspect_stage(path: Path) -> dict:
    from pxr import Gf, Usd, UsdGeom, UsdPhysics, UsdShade, UsdUtils

    stage = Usd.Stage.Open(str(path))
    if not stage:
        raise ValueError(f"USD stage unavailable: {path.name}")
    bodies = [
        UsdPhysics.RigidBodyAPI(prim)
        for prim in stage.Traverse()
        if prim.HasAPI(UsdPhysics.RigidBodyAPI)
        and UsdPhysics.RigidBodyAPI(prim).GetRigidBodyEnabledAttr().Get()
    ]
    colliders = [
        prim
        for prim in stage.Traverse()
        if prim.HasAPI(UsdPhysics.CollisionAPI)
        and UsdPhysics.CollisionAPI(prim).GetCollisionEnabledAttr().Get()
    ]
    kilograms_per_unit = UsdPhysics.GetStageKilogramsPerUnit(stage)
    body_masses = []
    for body in bodies:
        mass_attr = UsdPhysics.MassAPI(body.GetPrim()).GetMassAttr()
        if not mass_attr or not mass_attr.HasAuthoredValueOpinion() or mass_attr.Get() is None:
            body_masses.append(None)
            continue
        body_masses.append(mass_attr.Get() * kilograms_per_unit)
    total_mass = (
        sum(body_masses) if body_masses and None not in body_masses else None
    )

    approximations = Counter()
    materials = Counter()
    unbound = 0
    incomplete_materials = 0
    meters_per_unit = UsdGeom.GetStageMetersPerUnit(stage)
    collision_range = Gf.Range3d()
    bbox_cache = UsdGeom.BBoxCache(
        Usd.TimeCode.Default(), ["default", "guide", "proxy", "render"], False, True
    )
    for collider in colliders:
        if collider.IsA(UsdGeom.Boundable):
            collision_range.UnionWith(bbox_cache.ComputeWorldBound(collider).ComputeAlignedRange())
        collision = UsdPhysics.MeshCollisionAPI(collider)
        approximations[
            str(collision.GetApproximationAttr().Get()) if collision else str(collider.GetTypeName())
        ] += 1
        material, _ = UsdShade.MaterialBindingAPI(collider).ComputeBoundMaterial("physics")
        if not material or not material.GetPrim().HasAPI(UsdPhysics.MaterialAPI):
            unbound += 1
            continue
        physical = UsdPhysics.MaterialAPI(material.GetPrim())
        attributes = [
            physical.GetStaticFrictionAttr(),
            physical.GetDynamicFrictionAttr(),
            physical.GetRestitutionAttr(),
        ]
        if not all(attr.HasAuthoredValueOpinion() and attr.Get() is not None for attr in attributes):
            incomplete_materials += 1
            continue
        coefficients = tuple(round(attr.Get(), 6) for attr in attributes)
        materials[coefficients] += 1

    return {
        "openusd_version": ".".join(map(str, Usd.GetVersion())),
        "default_prim": str(stage.GetDefaultPrim().GetPath()) if stage.GetDefaultPrim() else None,
        "up_axis": str(UsdGeom.GetStageUpAxis(stage)),
        "meters_per_unit": meters_per_unit,
        "kilograms_per_unit": kilograms_per_unit,
        "mass_kg": total_mass,
        "body_masses_kg": body_masses,
        "bodies": len(bodies),
        "colliders": len(colliders),
        "collision_approximations": dict(sorted(approximations.items())),
        "authored_collision_aabb_extent_mm": (
            [round(value * meters_per_unit * 1000, 3) for value in collision_range.GetSize()]
            if not collision_range.IsEmpty() else None
        ),
        "joints": sum(prim.IsA(UsdPhysics.Joint) for prim in stage.Traverse()),
        "unresolved_dependencies": sorted(map(str, UsdUtils.ComputeAllDependencies(str(path))[2])),
        "unbound_colliders": unbound,
        "colliders_with_unauthored_material_values": incomplete_materials,
        "material_triplets": [
            {"values": list(values), "colliders": count}
            for values, count in sorted(materials.items())
        ],
    }
