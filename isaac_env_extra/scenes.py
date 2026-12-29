"""실행할 장면을 USD 파일로 만듭니다 (pxr 만 씀). 물리 엔진은 이 파일을 열어 시간만 진행시킵니다.

장면을 파일로 만들어 두는 이유: 같은 파일을 Isaac Sim 과 CPU 용 PhysX(ovphysx)에서 똑같이 열 수 있습니다.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics, UsdShade, Vt

import parts

ASSET = "/World/Asset"
SOFT = "/World/Soft"
DRIVE_HZ = 1.0                       # [제안] 관절 검사에서 관절을 미는 빠르기 (진동수, 임계 감쇠)
FREE_SWEEP_DEG = 90.0                # [제안] 한계가 없는 회전 관절을 밀어 보는 각도


def _base(out, cond, gravity=True, device="cpu"):
    st = Usd.Stage.CreateNew(str(out))
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    UsdPhysics.SetStageKilogramsPerUnit(st, 1.0)
    st.SetDefaultPrim(UsdGeom.Xform.Define(st, "/World").GetPrim())
    sc = UsdPhysics.Scene.Define(st, "/World/PhysicsScene")
    sc.CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
    sc.CreateGravityMagnitudeAttr(-float(cond["common"]["gravity"][2]) if gravity else 0.0)
    p = sc.GetPrim()
    p.AddAppliedSchema("PhysxSceneAPI")
    p.CreateAttribute("physxScene:timeStepsPerSecond", Sdf.ValueTypeNames.UInt).Set(round(1 / cond["common"]["physics_dt"]))
    p.CreateAttribute("physxScene:enableGPUDynamics", Sdf.ValueTypeNames.Bool).Set(device != "cpu")
    p.CreateAttribute("physxScene:broadphaseType", Sdf.ValueTypeNames.Token).Set("MBP" if device == "cpu" else "GPU")
    return st


def floor(st, cond=None, size=20.0):
    c = UsdGeom.Cube.Define(st, "/World/Floor")
    c.CreateSizeAttr(1.0)
    c.CreateExtentAttr([(-0.5,) * 3, (0.5,) * 3])
    c.AddTranslateOp().Set(Gf.Vec3d(0, 0, -0.025))
    c.AddScaleOp().Set(Gf.Vec3f(size, size, 0.05))
    c.CreateDisplayColorAttr([Gf.Vec3f(0.32, 0.36, 0.39)])
    if cond is None:
        return
    sm = cond["surface_material"]
    UsdPhysics.CollisionAPI.Apply(c.GetPrim())
    m = UsdShade.Material.Define(st, "/World/FloorMaterial")
    api = UsdPhysics.MaterialAPI.Apply(m.GetPrim())
    api.CreateStaticFrictionAttr(sm["static_friction"])
    api.CreateDynamicFrictionAttr(sm["dynamic_friction"])
    api.CreateRestitutionAttr(sm["restitution"])
    m.GetPrim().AddAppliedSchema("PhysxMaterialAPI")
    for k in ("friction", "restitution"):
        m.GetPrim().CreateAttribute(f"physxMaterial:{k}CombineMode", Sdf.ValueTypeNames.Token).Set(sm[f"{k}_combine_mode"])
    UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(m, UsdShade.Tokens.weakerThanDescendants, "physics")


def _reference(st, usd_path):
    """에셋을 /World/Asset 아래에 붙입니다. Y-up 은 세워 주고, m 가 아닌 단위는 멈춥니다."""
    src = Usd.Stage.Open(str(usd_path))
    if abs(UsdGeom.GetStageMetersPerUnit(src) - 1.0) > 1e-9:
        raise ValueError(f"길이 단위가 m 가 아닌 에셋입니다 (metersPerUnit={UsdGeom.GetStageMetersPerUnit(src)}). "
                         "관절 위치와 관성까지 함께 바꿔야 해서 자동으로 고치지 않습니다. m 단위로 다시 내보내 주세요")
    root = src.GetDefaultPrim()
    if not root:
        kids = src.GetPseudoRoot().GetChildren()
        if len(kids) != 1:
            raise ValueError("defaultPrim 이 없고 최상위 prim 이 여러 개입니다. defaultPrim 을 지정해 주세요")
        root = kids[0]
    anchor = UsdGeom.Xform.Define(st, ASSET)
    inner = st.DefinePrim(ASSET + "/Model")
    inner.GetReferences().AddReference(str(Path(usd_path).resolve()), root.GetPath())
    parts.uninstance(st, ASSET)
    for p in list(Usd.PrimRange(inner)):                 # 에셋에 딸려 온 물리 장면은 끔 (중력, 시간 간격이 겹침)
        if p.IsA(UsdPhysics.Scene):
            p.SetActive(False)
    up = np.eye(3) if UsdGeom.GetStageUpAxis(src) == UsdGeom.Tokens.z else np.array([[1., 0, 0], [0, 0, -1], [0, 1, 0]])
    return anchor.MakeMatrixXform(), up


def _matrix(r, p):
    m = np.eye(4)
    m[:3, :3], m[3, :3] = np.asarray(r).T, p
    return Gf.Matrix4d(m.tolist())


def usd_poses(st, body_paths):
    cache = UsdGeom.XformCache()
    return {b: parts.split(cache.GetLocalToWorldTransform(st.GetPrimAtPath(b)))[:2] for b in body_paths}


def root_body(js, body_paths, masses):
    """밑판. 세상에 고정된 부품 > 어느 관절에서도 자식이 아닌 부품 > 가장 무거운 부품 순으로 고릅니다."""
    held = [b for j in js if j.world_side is not None for b in j.body if b]
    if held:
        return held[0]
    child = {j.body[1] for j in js}
    parent = {j.body[0] for j in js}
    tops = [b for b in body_paths if b in parent and b not in child] or list(body_paths)
    return max(tops, key=lambda b: masses.get(b) or 0.0)


class PartsScene:
    """여러 부품 에셋의 장면. target 을 주면 관절 검사(그 관절을 끝까지 밀기), yaw 를 주면 빗면, 없으면 떨어뜨리기."""
    hidden, ramp, show_floor = (), None, True

    def __init__(self, out, usd_path, cond, rot, dxy, height, target=None, yaw=None):
        st = self.stage = _base(out, cond, gravity=target is None)
        self.path = Path(out)
        op, up = _reference(st, usd_path)
        op.Set(_matrix(up, (0, 0, 0)))                   # 흔들기 전의 똑바로 선 자세
        self.bodies = [str(b.GetPath()) for b in parts.bodies(st, ASSET)]
        if not self.bodies:
            raise ValueError("강체가 없는 에셋입니다")
        js = parts.joints(st, self.bodies, ASSET)
        masses = {b: UsdPhysics.MassAPI(st.GetPrimAtPath(b)).GetMassAttr().Get() or 0.0 for b in self.bodies}
        self.root = root_body(js, self.bodies, masses)
        self.colliders = parts.body_colliders(st, self.bodies, ASSET)
        if not any(self.colliders.values()):
            raise ValueError("충돌 형상이 없습니다")

        self.released = []                               # 세상에 고정한 관절은 풉니다 (USD 의 원점 고정과 새 위치가 어긋나므로)
        for j in js:
            if j.world_side is not None:
                prim = st.GetPrimAtPath(j.path)
                had_root = prim.HasAPI(UsdPhysics.ArticulationRootAPI)
                prim.SetActive(False)
                if had_root:
                    UsdPhysics.ArticulationRootAPI.Apply(st.GetPrimAtPath(self.root))
                self.released.append(j.name)
        self.joints = [j for j in js if j.world_side is None and j.type in ("revolute", "prismatic", "fixed", "ball")]

        self.upright = usd_poses(st, [self.root])[self.root][1]
        r = np.asarray(rot) @ up
        if yaw is not None:
            r = self._ramp_rotation(cond["tests"]["incline"], yaw) @ r
        op.Set(_matrix(r, (0, 0, 0)))
        if yaw is None:
            z = parts.lowest_z(self.colliders, usd_poses(st, self.bodies))
            op.Set(_matrix(r, (dxy[0], dxy[1], height - z)))
        else:
            op.Set(_matrix(r, self._ramp_position(usd_poses(st, self.bodies), dxy)))
        self.start = usd_poses(st, self.bodies)
        self._start_joints()
        self.target = None
        if target is None:
            floor(st, cond, size=20.0 if yaw is None else 40.0)
        else:
            self._push(*target)
        if yaw is not None:
            self._add_ramp()
        st.Save()

    def _ramp_rotation(self, tcfg, yaw_deg):
        """isaac_env 의 빗면과 같은 순서: 흔들고, 법선 둘레로 돌리고, 빗면에 눕힘."""
        th, yaw = np.radians(tcfg["angle_deg"]) / 2, np.radians(yaw_deg) / 2
        self.ramp = tcfg
        return parts.quat_to_mat([np.cos(th), 0, np.sin(th), 0]) @ parts.quat_to_mat([np.cos(yaw), 0, 0, np.sin(yaw)])

    def _ramp_position(self, poses, dpos):
        """isaac_env tests_isaac/incline.py start_on_ramp 와 같은 규칙. 부품 전체를 한 덩어리로 보고 놓습니다."""
        from tests_isaac.incline import START_DEFAULTS, slope_axes
        c = {**START_DEFAULTS, **self.ramp.get("start", {})}
        d, n = slope_axes(np.radians(self.ramp["angle_deg"]))
        along, height, side = [], [], []
        for b, cs in self.colliders.items():
            for pts, rad in cs:
                w = poses[b][0] + pts @ poses[b][1].T
                along += [(w @ d).min() - rad, (w @ d).max() + rad]
                height.append((w @ n).min() - rad)
                side += [w[:, 1].min() - rad, w[:, 1].max() + rad]
        length = max(along) - min(along)
        travel_max = self.ramp["ramp"]["length_m"] - length - c["start_margin_m"]
        if travel_max <= 0:
            raise ValueError("에셋이 빗면보다 깁니다")
        want = max(c["travel_min_m"], c["travel_body_mult"] * length)
        travel = min(want, travel_max)
        self.ramp_start = dict(travel_m=float(travel), body_len_slope_mm=float(length * 1000),
                               travel_clamped=bool(want > travel_max))
        return ((-travel - max(along) + dpos[0]) * d + (c["start_gap_m"] - min(height)) * n
                + np.array([0, dpos[1] - (max(side) + min(side)) / 2, 0]))

    def _add_ramp(self):
        from tests_isaac.incline import ramp_pose
        center, quat, size = ramp_pose(self.ramp)
        c = UsdGeom.Cube.Define(self.stage, "/World/Ramp")
        c.CreateSizeAttr(1.0)
        c.CreateExtentAttr([(-0.5,) * 3, (0.5,) * 3])
        c.AddTranslateOp().Set(Gf.Vec3d(*map(float, center)))
        c.AddOrientOp().Set(Gf.Quatf(float(quat[0]), *map(float, quat[1:])))
        c.AddScaleOp().Set(Gf.Vec3f(*map(float, size)))
        UsdPhysics.CollisionAPI.Apply(c.GetPrim())
        UsdShade.MaterialBindingAPI.Apply(c.GetPrim()).Bind(
            UsdShade.Material(self.stage.GetPrimAtPath("/World/FloorMaterial")), UsdShade.Tokens.weakerThanDescendants, "physics")

    def _start_joints(self):
        """파일에서 이미 열려 있는 관절의 위치를 엔진에 알려 줍니다.

        PhysX articulation 은 부품이 놓인 자리가 아니라 관절 상태 값(없으면 0)에서 시작합니다. 50 mm 열린 채 저장된
        서랍이 첫 step 에 0 mm 로 순간 이동하는 것을 막습니다. 파일에 상태 값이 있으면 그대로 둡니다.
        """
        self.joint_state_added = []
        for j in self.joints:
            if j.type not in ("revolute", "prismatic"):
                continue
            pos = j.state(self.start)["position"]
            axis = "angular" if j.type == "revolute" else "linear"
            attr, prim = f"state:{axis}:physics:position", self.stage.GetPrimAtPath(j.path)
            if abs(pos) < 1e-3 or prim.GetAttribute(attr).HasAuthoredValue():
                continue
            prim.AddAppliedSchema(f"PhysicsJointStateAPI:{axis}")
            prim.CreateAttribute(attr, Sdf.ValueTypeNames.Float).Set(float(pos if axis == "angular" else pos / 1000))
            self.joint_state_added.append(j.name)

    def _push(self, name, side, contact=False):
        """밑판을 세상에 고정하고, 관절 하나를 한쪽 끝으로 밉니다. 중력은 끕니다.

        PhysX 는 관절로 이어진 두 부품의 충돌을 기본으로 끕니다 (파일의 collisionEnabled). 그래서 앞이 막힌 서랍도
        그대로 뚫고 나옵니다. contact=True 는 그 충돌을 켜서 실제로 걸리는 것이 있는지 봅니다.
        """
        st = self.stage
        if contact:                                      # articulation 은 이어진 부품의 충돌을 항상 끄므로 일반 관절로 계산
            for q in Usd.PrimRange(st.GetPrimAtPath(ASSET)):
                q.RemoveAPI(UsdPhysics.ArticulationRootAPI)
                q.RemoveAppliedSchema("PhysxArticulationAPI")
        p, r = self.start[self.root]
        fix = UsdPhysics.FixedJoint.Define(st, "/World/HoldBase")
        fix.CreateBody1Rel().SetTargets([self.root])
        q = _matrix(r, p).ExtractRotationQuat()
        fix.CreateLocalPos0Attr(Gf.Vec3f(*map(float, p)))
        fix.CreateLocalRot0Attr(Gf.Quatf(q))
        w = (2 * np.pi * DRIVE_HZ) ** 2, 4 * np.pi * DRIVE_HZ      # 가속도 방식이라 질량과 무관
        for j in self.joints:
            if not j.movable:
                continue
            free = (0.0 if j.type == "prismatic" else -FREE_SWEEP_DEG, 0.0 if j.type == "prismatic" else FREE_SWEEP_DEG)
            lo, hi = (j.low, j.high) if j.low is not None else free
            now = j.state(self.start)["position"]
            goal = {"low": lo, "high": hi}[side] if j.name == name else now     # 다른 관절은 제자리에 붙듦
            kind = "angular" if j.type == "revolute" else "linear"
            prim = st.GetPrimAtPath(j.path)
            if contact and j.name == name:
                UsdPhysics.Joint(prim).CreateCollisionEnabledAttr(True)
            d = UsdPhysics.DriveAPI.Apply(prim, kind)
            k = np.pi / 180 if kind == "angular" else 1.0          # 회전은 USD 가 도 단위를 씀
            for a in prim.GetAttributes():               # 관절 마찰이 미는 힘보다 크면 끝까지 못 감. 여기서는 범위와 걸림만 봄
                if a.GetName() == "physxJoint:jointFriction" or (
                        a.GetName().startswith("physxJointAxis:") and "riction" in a.GetName()):
                    a.Set(0.0)
            d.CreateTypeAttr("acceleration")
            d.CreateStiffnessAttr(float(w[0] * k))
            d.CreateDampingAttr(float(w[1] * k))
            d.CreateMaxForceAttr(float("inf"))
            d.CreateTargetVelocityAttr(0.0)
            d.CreateTargetPositionAttr(float(goal if kind == "angular" else goal / 1000))
            if j.name == name:
                self.target = dict(joint=j.name, side=side, contact=contact, goal=float(goal), start=float(now),
                                   unit=j.unit)
        if self.target is None:
            raise ValueError(f"움직이는 관절이 아닙니다: {name}")


class SpinScene:
    """본체 하나만 남기고 무중력에서 돌리는 장면. 규칙은 isaac_env 의 회전 검사와 같습니다 (common/spin_math.py).

    부품을 모두 두면 얹힌 부품이 원심력으로 날아가 축 이탈이 관성 때문인지 알 수 없습니다. 나머지 부품과 관절은 끕니다.
    """
    released, joints, joint_state_added, target, ramp, show_floor = (), (), (), None, None, False

    def __init__(self, out, usd_path, cond, body_name, condition, seed):
        from common.spin_math import (CONDITIONS, authored_inertia, combine, compare_declared, role_and_expectation,
                                      spin_start, usd_solids)
        tcfg, k = cond["tests"]["spin"], CONDITIONS.index(condition)
        st = self.stage = _base(out, cond, gravity=False)
        self.path = Path(out)
        op, up = _reference(st, usd_path)
        op.Set(_matrix(up, (0, 0, 0)))
        every = [str(b.GetPath()) for b in parts.bodies(st, ASSET)]
        picked = [b for b in every if b.rsplit("/", 1)[-1] == body_name]
        if len(picked) != 1:
            raise ValueError(f"spin_body '{body_name}' 와 이름이 같은 부품이 {len(picked)}개입니다. 있는 부품: "
                             + ", ".join(b.rsplit("/", 1)[-1] for b in every))
        self.root = picked[0]
        if any(b != self.root and (b.startswith(self.root + "/") or self.root.startswith(b + "/")) for b in every):
            raise ValueError("본체와 다른 부품이 서로의 하위에 있어 본체만 남길 수 없습니다")
        self.hidden = tuple(b for b in every if b != self.root)
        off = [str(p.GetPath()) for p in Usd.PrimRange(st.GetPrimAtPath(ASSET)) if p.IsA(UsdPhysics.Joint)]
        for path in [*off, *self.hidden]:                # 경로로 모아 두고 끔. 부모를 끄면 아래 prim 은 사라짐
            if st.GetPrimAtPath(path):
                st.GetPrimAtPath(path).SetActive(False)
        self.bodies = [self.root]
        body = st.GetPrimAtPath(self.root)
        # 본체 좌표가 세상 좌표와 나란히 시작하게 돌립니다 (MuJoCo 회전 검사와 같음)
        r = usd_poses(st, self.bodies)[self.root][1].T @ up
        op.Set(_matrix(r, (0, 0, 0)))
        self.colliders = parts.body_colliders(st, self.bodies, ASSET)
        solids = usd_solids(st, body, [p for p in Usd.PrimRange(body) if p.HasAPI(UsdPhysics.CollisionAPI)])
        geo, mass_api = combine(solids), UsdPhysics.MassAPI(body)
        declared = authored_inertia(body)
        mass, com = mass_api.GetMassAttr().Get(), mass_api.GetCenterOfMassAttr().Get()
        self.com_local = np.array(com, float) if com is not None and np.all(np.isfinite(com)) else geo["com"]
        self.axis = geo["axes"][:, k]
        role, expected = role_and_expectation(geo["moments"], k, tcfg["degenerate_pct"])
        self.omega, dxy, perturb = spin_start(self.axis, seed, tcfg, cond["common"]["perturb"])
        r_max = max(float(np.linalg.norm(p - self.com_local, axis=1).max()) + rad for p, rad in self.colliders[self.root])
        z = tcfg["start_height_m"]
        z += max(0.0, r_max + tcfg["min_floor_clearance_m"] - z - self.com_local[2])
        here = usd_poses(st, self.bodies)[self.root][0]
        op.Set(_matrix(r, np.array([*dxy, z]) - here))
        self.start = usd_poses(st, self.bodies)
        self.upright = self.start[self.root][1]
        UsdPhysics.RigidBodyAPI(body).CreateAngularVelocityAttr(Gf.Vec3f(*map(float, np.degrees(self.omega))))
        UsdPhysics.RigidBodyAPI(body).CreateVelocityAttr(Gf.Vec3f(0, 0, 0))
        body.AddAppliedSchema("PhysxRigidBodyAPI")
        for name, kind, value in (("angularDamping", Sdf.ValueTypeNames.Float, float(tcfg["angular_damping"])),
                                  ("linearDamping", Sdf.ValueTypeNames.Float, 0.0),
                                  ("sleepThreshold", Sdf.ValueTypeNames.Float, 0.0),
                                  ("enableGyroscopicForces", Sdf.ValueTypeNames.Bool, bool(tcfg["gyroscopic_forces"]))):
            body.CreateAttribute(f"physxRigidBody:{name}", kind).Set(value)
        off, ratio = compare_declared(geo, declared, k, float(mass)) if mass else (float("nan"), float("nan"))
        number = lambda v: float(v) if np.isfinite(v) else None   # noqa: E731
        self.info = dict(spin_body=body_name, hidden_parts=[b.rsplit("/", 1)[-1] for b in self.hidden],
                         omega_rev_s=float(tcfg["omega_rev_s"]), axis_role=role, expected_stable=str(expected),
                         inertia_authored=declared is not None, decl_vs_geom_axis_deg=number(off), inertia_ratio=number(ratio),
                         com_offset_mm=float(np.linalg.norm(self.com_local - geo["com"]) * 1000),
                         axis_tilt_deg=perturb["axis_tilt_deg"])
        st.Save()


class SoftScene:
    """연체 장면. 고른 메시를 세상 좌표 삼각형 하나로 합쳐 /World/Soft/mesh 에 둡니다. 연체 설정은 Isaac 이 붙입니다."""

    def __init__(self, out, usd_path, cond, rot, dxy, height, mesh_prim=None):
        src = Usd.Stage.Open(str(usd_path))
        k = UsdGeom.GetStageMetersPerUnit(src)
        cache = UsdGeom.XformCache()
        picked = [p for p in src.Traverse() if p.IsA(UsdGeom.Mesh) and UsdGeom.Mesh(p).GetPointsAttr().Get()
                  and (mesh_prim is None or str(p.GetPath()).startswith("/" + mesh_prim.strip("/")))]
        if mesh_prim is None and len(picked) > 1:
            raise ValueError("메시가 여러 개입니다. assets_extra.csv 의 mesh_prim 에 쓸 메시를 적어 주세요: "
                             + ", ".join(str(p.GetPath()) for p in picked))
        if not picked:
            raise ValueError(f"메시를 찾지 못했습니다: {mesh_prim}")
        pts, tris, n = [], [], 0
        for p in picked:
            a, t = parts.triangles(p, cache)
            pts.append(a)
            tris.append(t + n)
            n += len(a)
        pts, tris = np.concatenate(pts) * k, np.concatenate(tris)
        up = np.eye(3) if UsdGeom.GetStageUpAxis(src) == UsdGeom.Tokens.z else np.array([[1., 0, 0], [0, 0, -1], [0, 1, 0]])
        pts = pts @ (np.asarray(rot) @ up).T
        pts -= (pts.min(0) + pts.max(0)) / 2
        pts += [dxy[0], dxy[1], height - pts[:, 2].min()]
        used = np.unique(tris)                           # 면에 안 쓰인 점 제거 + 같은 자리 점 합치기 (UV 이음매 때문에 갈라진 메시)
        key, inv = np.unique(np.round(pts[used], 7), axis=0, return_inverse=True)
        remap = np.zeros(len(pts), int)
        remap[used] = inv.reshape(-1)
        tris = remap[tris]
        tris = tris[(tris[:, 0] != tris[:, 1]) & (tris[:, 1] != tris[:, 2]) & (tris[:, 2] != tris[:, 0])]
        self.points, self.tris = key, tris
        self.open_edges = open_edges(tris)
        st = self.stage = _base(out, cond, device="gpu")
        self.path = Path(out)
        floor(st, cond)
        UsdGeom.Xform.Define(st, SOFT)
        write_mesh(st, SOFT + "/mesh", key, tris)
        st.Save()


def open_edges(tris):
    """한 면에만 쓰인 모서리 수. 0 이면 닫힌 메시 (속이 찬 연체로 만들 수 있음)."""
    e = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
    return int((np.unique(e, axis=0, return_counts=True)[1] == 1).sum())


def write_mesh(st, path, pts, tris, color=(0.80, 0.55, 0.30)):
    m = UsdGeom.Mesh.Define(st, path)
    m.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(np.asarray(pts, np.float32)))
    m.CreateFaceVertexCountsAttr(Vt.IntArray([3] * len(tris)))
    m.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(np.asarray(tris, np.int32).reshape(-1)))
    m.CreateSubdivisionSchemeAttr("none")
    m.CreateDoubleSidedAttr(True)
    m.CreateDisplayColorAttr([Gf.Vec3f(*color)])
    m.CreateExtentAttr(UsdGeom.PointBased.ComputeExtent(m.GetPointsAttr().Get()))
    return m


# ---------------------------------------------------------------- 재생용 파일

def _replay_stage(fps, n):
    st = Usd.Stage.CreateInMemory()
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    st.SetTimeCodesPerSecond(fps)
    st.SetFramesPerSecond(fps)
    st.SetStartTimeCode(0)
    st.SetEndTimeCode(max(n - 1, 0))
    st.SetDefaultPrim(UsdGeom.Xform.Define(st, "/World").GetPrim())
    return st


def bake_parts(out, usd_path, scene, frames, fps):
    """기록한 자세를 애니메이션으로 저장. 물리는 꺼 둡니다."""
    st = _replay_stage(fps, len(frames))
    op, up = _reference(st, usd_path)
    op.Set(_matrix(up, (0, 0, 0)))
    for p in list(Usd.PrimRange(st.GetPrimAtPath(ASSET))):
        if p.IsA(UsdPhysics.Joint):
            p.SetActive(False)
        elif p.HasAPI(UsdPhysics.CollisionAPI):
            UsdPhysics.CollisionAPI(p).CreateCollisionEnabledAttr(False)
    cache = UsdGeom.XformCache()                         # 크기는 자세를 바꾸기 전에 모두 읽어 둠
    scales = [parts.split(cache.GetLocalToWorldTransform(st.GetPrimAtPath(b)))[2] for b in scene.bodies]
    for i, (b, scale) in enumerate(zip(scene.bodies, scales)):
        prim = st.GetPrimAtPath(b)
        UsdPhysics.RigidBodyAPI(prim).CreateRigidBodyEnabledAttr(False)
        x = UsdGeom.Xformable(prim)
        op = x.MakeMatrixXform()
        x.SetResetXformStack(True)
        for f, pose in enumerate(frames):
            m = np.eye(4)
            m[:3, :3] = (parts.quat_to_mat(pose[i, 3:]) * scale).T
            m[3, :3] = pose[i, :3]
            op.Set(Gf.Matrix4d(m.tolist()), f)
    if scene.target is None and scene.show_floor:
        floor(st)
    if scene.ramp:
        from replay import static_ramp
        static_ramp(st, scene.ramp)
    for b in scene.hidden:                               # 회전 검사에서 뺀 부품은 영상에서도 숨김
        st.GetPrimAtPath(b).SetActive(False)
    st.Flatten().Export(str(out))                        # 원본 에셋이 없어도 열리게 합침 (질감 이미지는 빠질 수 있음)


def bake_soft(out, frames, tris, fps):
    st = _replay_stage(fps, len(frames))
    m = write_mesh(st, "/World/Soft", frames[0], tris)
    for f, pts in enumerate(frames):
        a = Vt.Vec3fArray.FromNumpy(np.asarray(pts, np.float32))
        m.GetPointsAttr().Set(a, f)
        m.GetExtentAttr().Set(UsdGeom.PointBased.ComputeExtent(a), f)
    floor(st)
    st.Export(str(out))
