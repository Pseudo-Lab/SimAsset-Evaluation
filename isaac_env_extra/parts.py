"""USD 에셋 읽기와 분류 (pxr 과 numpy 만 씀, Isaac·GPU 필요 없음)

분류
  rigid    강체 1개                → 기존 isaac_env 로 돌립니다
  parts    강체 2개 이상            → 이 폴더. 관절로 이어졌거나(서랍, 문, 손잡이) 따로 노는 부품(뚜껑)
  soft     연체 설정이 이미 들어 있음  → 이 폴더. assets_extra.csv 에 물성값이 필요합니다
  mesh     물리 정보 없는 메시        → 연체로 돌리려면 assets_extra.csv 에 kind 와 물성값을 적습니다
"""
from __future__ import annotations

import numpy as np
from pxr import Gf, Usd, UsdGeom, UsdPhysics

AXES = {"X": 0, "Y": 1, "Z": 2}


# ---------------------------------------------------------------- 자세 계산

def split(m: Gf.Matrix4d):
    """4x4 행렬 → 위치, 회전 행렬(열 벡터 규칙), 크기."""
    a = np.array(m, float)
    rows = a[:3, :3]
    scale = np.linalg.norm(rows, axis=1)
    rot = (rows / scale[:, None]).T
    if np.linalg.det(rot) < 0:
        raise ValueError("거울 반전된 크기(음수 scale)는 지원하지 않습니다")
    return a[3, :3].copy(), rot, scale


def quat_to_mat(q):
    w, x, y, z = np.asarray(q, float) / np.linalg.norm(q)
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def _gfq(q):
    return np.array([q.GetReal(), *q.GetImaginary()], float) if q is not None else np.array([1.0, 0, 0, 0])


# ---------------------------------------------------------------- 에셋 읽기

def uninstance(stage, root="/"):
    """USD instance 를 풉니다. 안 풀면 그 안의 부품과 충돌 형상이 목록에서 빠집니다."""
    while True:
        found = [p for p in Usd.PrimRange(stage.GetPrimAtPath(root)) if p.IsInstance()]
        if not found:
            return
        for p in found:
            p.SetInstanceable(False)


def bodies(stage, root="/"):
    return [p for p in Usd.PrimRange(stage.GetPrimAtPath(root)) if p.HasAPI(UsdPhysics.RigidBodyAPI)
            and UsdPhysics.RigidBodyAPI(p).GetRigidBodyEnabledAttr().Get() is not False]


def owner(prim, body_paths):
    """충돌 형상이나 관절 대상이 속한 강체 경로. 강체가 아니면 None (= 세상에 고정)."""
    while prim and prim.IsValid() and not prim.IsPseudoRoot():
        if str(prim.GetPath()) in body_paths:
            return str(prim.GetPath())
        prim = prim.GetParent()
    return None


class Joint:
    """관절 하나. 두 강체 자세만 있으면 관절 위치와 어긋남을 계산합니다 (엔진과 무관)."""

    def __init__(self, stage, prim, body_paths):
        j = UsdPhysics.Joint(prim)
        self.path = str(prim.GetPath())
        self.name = prim.GetName()
        self.type = {"PhysicsRevoluteJoint": "revolute", "PhysicsPrismaticJoint": "prismatic",
                     "PhysicsFixedJoint": "fixed", "PhysicsSphericalJoint": "ball"}.get(str(prim.GetTypeName()),
                                                                                        str(prim.GetTypeName()))
        if self.type == "PhysicsJoint" and all(self._locked(prim, a) for a in ("transX", "transY", "transZ")):
            self.type = "ball"                           # 위치만 묶고 회전은 자유. 호스·케이블을 토막으로 이을 때 씀
        self.body, self.local_p, self.local_r = [], [], []
        cache = UsdGeom.XformCache()
        for rel, pos, rot in ((j.GetBody0Rel(), j.GetLocalPos0Attr(), j.GetLocalRot0Attr()),
                              (j.GetBody1Rel(), j.GetLocalPos1Attr(), j.GetLocalRot1Attr())):
            targets = rel.GetTargets()
            target = stage.GetPrimAtPath(targets[0]) if targets else None
            body = owner(target, body_paths) if target else None
            p = np.array(pos.Get() or (0, 0, 0), float)
            r = quat_to_mat(_gfq(rot.Get()))
            if target and target.IsValid():              # 대상 prim 의 크기를 반영하고 강체(없으면 세상) 좌표로 옮김
                tp, tr, ts = split(cache.GetLocalToWorldTransform(target))
                wp, wr = tp + tr @ (p * ts), tr @ r
                if body:
                    bp, br, _ = split(cache.GetLocalToWorldTransform(stage.GetPrimAtPath(body)))
                    p, r = br.T @ (wp - bp), br.T @ wr
                else:
                    p, r = wp, wr
            self.body.append(body)
            self.local_p.append(p)
            self.local_r.append(r)
        self.axis, self.low, self.high = None, None, None
        if self.type in ("revolute", "prismatic"):
            t = UsdPhysics.RevoluteJoint(prim) if self.type == "revolute" else UsdPhysics.PrismaticJoint(prim)
            self.axis = AXES[str(t.GetAxisAttr().Get() or "X")]
            lo, hi = t.GetLowerLimitAttr().Get(), t.GetUpperLimitAttr().Get()
            k = 1.0 if self.type == "revolute" else 1000.0    # 회전은 도, 직선은 mm 로 보고
            big = 1e6
            if lo is not None and hi is not None and lo <= hi and abs(lo) < big and abs(hi) < big:
                self.low, self.high = lo * k, hi * k

    @staticmethod
    def _locked(prim, axis):
        lim = UsdPhysics.LimitAPI.Get(prim, axis)
        lo, hi = lim.GetLowAttr().Get(), lim.GetHighAttr().Get()
        return lo is not None and hi is not None and lo > hi    # USD 규칙: 낮은 값이 높은 값보다 크면 잠긴 축

    @property
    def movable(self):
        return self.type in ("revolute", "prismatic")

    @property
    def unit(self):
        return "mm" if self.type == "prismatic" else "deg"

    @property
    def world_side(self):
        """세상에 붙은 쪽 번호(0 또는 1). 두 강체를 잇는 관절이면 None."""
        return next((i for i, b in enumerate(self.body) if b is None), None)

    def state(self, poses: dict) -> dict:
        """poses: 강체 경로 → (위치 m, 회전 행렬). 관절 위치, 틈(mm), 축 틀어짐(deg)."""
        w = []
        for b, p, r in zip(self.body, self.local_p, self.local_r):
            bp, br = poses[b] if b else (np.zeros(3), np.eye(3))
            w.append((bp + br @ p, br @ r))
        (p0, r0), (p1, r1) = w
        d, rel = r0.T @ (p1 - p0), r0.T @ r1
        ang = np.degrees(np.arccos(np.clip((np.trace(rel) - 1) / 2, -1, 1)))
        if self.type == "prismatic":
            off = np.delete(d, self.axis)
            return dict(position=d[self.axis] * 1000, gap_mm=np.linalg.norm(off) * 1000, twist_deg=ang)
        if self.type == "revolute":
            a, b, c = self.axis, (self.axis + 1) % 3, (self.axis + 2) % 3
            pos = np.degrees(np.arctan2(rel[c, b] - rel[b, c], rel[b, b] + rel[c, c]))
            tilt = np.degrees(np.arccos(np.clip(rel[a, a], -1, 1)))
            return dict(position=pos, gap_mm=np.linalg.norm(d) * 1000, twist_deg=tilt)
        if self.type == "ball":                          # 위치 = 처음 방향에서 꺾인 각도
            return dict(position=ang, gap_mm=np.linalg.norm(d) * 1000, twist_deg=0.0)
        return dict(position=0.0, gap_mm=np.linalg.norm(d) * 1000, twist_deg=ang)


def joints(stage, body_paths, root="/"):
    return [Joint(stage, p, body_paths) for p in Usd.PrimRange(stage.GetPrimAtPath(root))
            if p.IsA(UsdPhysics.Joint) and UsdPhysics.Joint(p).GetJointEnabledAttr().Get() is not False]


def collider_points(prim, up="Z"):
    """충돌 형상의 점(prim 좌표)과 반지름. 최저점 = min(점 z - 반지름)."""
    ring = [(np.cos(a), np.sin(a)) for a in np.linspace(0, 2 * np.pi, 48, endpoint=False)]
    if prim.IsA(UsdGeom.Mesh):
        pts = UsdGeom.Mesh(prim).GetPointsAttr().Get()
        return (np.array(pts, float), 0.0) if pts else (np.zeros((0, 3)), 0.0)
    if prim.IsA(UsdGeom.Cube):
        s = (UsdGeom.Cube(prim).GetSizeAttr().Get() or 2.0) / 2
        return np.array([[x, y, z] for x in (-s, s) for y in (-s, s) for z in (-s, s)]), 0.0
    if prim.IsA(UsdGeom.Sphere):
        return np.zeros((1, 3)), float(UsdGeom.Sphere(prim).GetRadiusAttr().Get() or 1.0)
    for cls in (UsdGeom.Cylinder, UsdGeom.Capsule, UsdGeom.Cone):
        if prim.IsA(cls):
            g = cls(prim)
            r, h, a = float(g.GetRadiusAttr().Get()), float(g.GetHeightAttr().Get()), AXES[str(g.GetAxisAttr().Get())]
            if cls is UsdGeom.Capsule:
                loc, rad = [(0, 0, -h / 2), (0, 0, h / 2)], r
            elif cls is UsdGeom.Cone:
                loc, rad = [(x * r, y * r, -h / 2) for x, y in ring] + [(0, 0, h / 2)], 0.0
            else:
                loc, rad = [(x * r, y * r, z) for x, y in ring for z in (-h / 2, h / 2)], 0.0
            return np.roll(np.array(loc, float), a + 1, axis=1), rad
    return np.zeros((0, 3)), 0.0


def body_colliders(stage, body_paths, root="/"):
    """강체 경로 → [(점들 (강체 좌표, m), 반지름 m)]. 강체 크기(scale)를 반영합니다."""
    cache = UsdGeom.XformCache()
    out = {b: [] for b in body_paths}
    for p in Usd.PrimRange(stage.GetPrimAtPath(root)):
        if not p.HasAPI(UsdPhysics.CollisionAPI) or UsdPhysics.CollisionAPI(p).GetCollisionEnabledAttr().Get() is False:
            continue
        b = owner(p, body_paths)
        if b is None:
            continue
        geoms = [q for q in Usd.PrimRange(p) if q.IsA(UsdGeom.Gprim)]    # Xform 에 CollisionAPI 를 건 에셋도 있음
        bp, br, _ = split(cache.GetLocalToWorldTransform(stage.GetPrimAtPath(b)))
        for g in geoms:
            pts, rad = collider_points(g)
            if not len(pts):
                continue
            m = np.array(cache.GetLocalToWorldTransform(g), float)
            world = pts @ m[:3, :3] + m[3, :3]
            out[b].append(((world - bp) @ br, rad * float(np.linalg.norm(m[:3, :3], axis=1).max())))
    return out


def lowest_z(colliders, poses):
    z = [float((poses[b][0][2] + pts @ poses[b][1][2]).min() - rad) for b, cs in colliders.items() for pts, rad in cs]
    return min(z) if z else float("nan")


def triangles(prim, cache):
    """메시 하나를 세상 좌표 삼각형으로."""
    mesh = UsdGeom.Mesh(prim)
    pts = np.array(mesh.GetPointsAttr().Get(), float)
    m = np.array(cache.GetLocalToWorldTransform(prim), float)
    counts, idx = mesh.GetFaceVertexCountsAttr().Get(), np.array(mesh.GetFaceVertexIndicesAttr().Get(), int)
    flip = (np.linalg.det(m[:3, :3]) < 0) != (str(mesh.GetOrientationAttr().Get()) == "leftHanded")
    tris, at = [], 0
    for n in counts:
        f = idx[at:at + n]
        tris += [(f[0], f[i + 1], f[i]) if flip else (f[0], f[i], f[i + 1]) for i in range(1, n - 1)]
        at += n
    return pts @ m[:3, :3] + m[3, :3], np.array(tris, int).reshape(-1, 3)


# ---------------------------------------------------------------- 분류와 점검

def inspect(usd_path) -> dict:
    """파일만 보고 알 수 있는 것. 물리는 돌리지 않습니다."""
    stage = Usd.Stage.Open(str(usd_path))
    if stage is None:
        raise ValueError(f"USD 를 열지 못했습니다: {usd_path}")
    stage.SetEditTarget(stage.GetSessionLayer())         # 원본 파일은 바꾸지 않음
    uninstance(stage)
    bs = bodies(stage)
    paths = [str(b.GetPath()) for b in bs]
    js = joints(stage, paths)
    cols = body_colliders(stage, paths)
    prims = list(stage.Traverse())
    cache = UsdGeom.XformCache()
    soft = [str(p.GetPath()) for p in prims if any("Deformable" in s and "Material" not in s for s in p.GetAppliedSchemas())]
    meshes = [str(p.GetPath()) for p in prims if p.IsA(UsdGeom.Mesh) or p.IsA(UsdGeom.TetMesh)]
    kind = "soft" if soft else "parts" if len(bs) > 1 else "rigid" if bs else "mesh" if meshes else "empty"
    notes = []
    if UsdGeom.GetStageMetersPerUnit(stage) != 1.0:
        notes.append(f"길이 단위가 m 가 아닙니다 (metersPerUnit={UsdGeom.GetStageMetersPerUnit(stage)})")
    if not stage.GetDefaultPrim() and len(stage.GetPseudoRoot().GetChildren()) != 1:
        notes.append("defaultPrim 이 없고 최상위 prim 이 여러 개입니다")
    masses = {}
    for b in bs:
        path = str(b.GetPath())
        m = UsdPhysics.MassAPI(b).GetMassAttr().Get() if b.HasAPI(UsdPhysics.MassAPI) else None
        masses[path] = float(m) if m else None
        if not m:
            notes.append(f"{b.GetName()}: 질량이 파일에 없습니다 (엔진이 밀도로 계산)")
        if not cols[path]:
            notes.append(f"{b.GetName()}: 충돌 형상이 없습니다 (바닥이나 다른 부품을 뚫고 지나감)")
            if not UsdPhysics.MassAPI(b).GetCenterOfMassAttr().HasAuthoredValue():
                notes.append(f"{b.GetName()}: 무게중심도 파일에 없습니다 (엔진이 부품 원점으로 잡음)")
    start = {str(b.GetPath()): split(cache.GetLocalToWorldTransform(b))[:2] for b in bs}
    for j in js:
        s = j.state(start)
        if s["gap_mm"] > 1.0 or (j.type != "fixed" and s["twist_deg"] > 1.0):
            notes.append(f"{j.name}: 관절 양쪽이 {s['gap_mm']:.1f} mm, {s['twist_deg']:.1f}도 어긋나 있습니다 "
                         "(시작하자마자 부품이 튀어 붙음)")
        if j.movable and j.low is not None and not j.low - 0.5 <= s["position"] <= j.high + 0.5:
            notes.append(f"{j.name}: 시작 위치 {s['position']:.1f} 가 한계 {j.low:.1f}~{j.high:.1f} {j.unit} 밖입니다")
        if j.type not in ("revolute", "prismatic", "fixed", "ball"):
            notes.append(f"{j.name}: {j.type} 은 위치 측정을 지원하지 않습니다")
        elif j.movable and j.low is None:
            notes.append(f"{j.name}: 움직임 한계가 없습니다")
        if j.world_side is not None:
            notes.append(f"{j.name}: 물체가 세상에 고정돼 있습니다 (낙하 검사 때는 풀고 돌림)")
        if j.world_side is None and j.body[0] == j.body[1]:
            notes.append(f"{j.name}: 관절 양쪽이 같은 부품입니다")
    ball = [stage.GetPrimAtPath(j.path) for j in js if j.type == "ball"]
    if ball and any(p.HasAPI(UsdPhysics.ArticulationRootAPI) for p in prims) and not any(
            "physxJointAxis" in a.GetName() and a.GetName().endswith("armature") and a.Get() for p in ball for a in p.GetAttributes()):
        notes.append(f"토막을 이은 관절 {len(ball)}개에 armature(관절 관성) 값이 없습니다. PhysX 에서 계산이 발산할 수 있습니다")
    linked = {b for j in js for b in j.body if b}
    if len(bs) > 1:
        notes += [f"{b.rsplit('/', 1)[-1]}: 관절 없이 따로 노는 부품입니다" for b in paths if b not in linked]
    return dict(kind=kind, up_axis=str(UsdGeom.GetStageUpAxis(stage)),
                meters_per_unit=UsdGeom.GetStageMetersPerUnit(stage), bodies=paths, masses_kg=masses,
                colliders={b: len(c) for b, c in cols.items()}, soft_prims=soft, meshes=meshes,
                joints=[dict(name=j.name, path=j.path, type=j.type, bodies=j.body, unit=j.unit if j.movable else None,
                             low=j.low, high=j.high) for j in js], notes=notes)
