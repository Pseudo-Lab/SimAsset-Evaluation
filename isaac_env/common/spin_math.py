"""회전 검사(spin) 공통 계산. isaac_env 와 isaac_env_extra 가 함께 씁니다.

충돌 형상으로 회전축을 정하고, 파일에 적힌 관성을 읽고, 시작 설정이 먹었는지 확인합니다.

MuJoCo simasset_env/tests/spin.py 와 같은 규칙입니다.
  - 회전축은 파일의 관성이 아니라 충돌 형상(균일 밀도)의 주축으로 정합니다. 그래야 파일 오류가 드러납니다.
  - 충돌 조각이 겹치면 겹친 부분을 두 번 셉니다 (MuJoCo 와 같음).
numpy 만 쓰고, USD 를 읽는 함수만 pxr 을 씁니다. 볼록 껍질은 scipy 를 씁니다 (Isaac Sim 에 들어 있음).
"""
from __future__ import annotations

import numpy as np

from common.geometry import qconj, qmul

CONDITIONS = ("geom_axis_min", "geom_axis_mid", "geom_axis_max")
SEGMENTS = 96                        # 원기둥·원뿔·캡슐을 점으로 바꿀 때 둘레 분할 수
NOT_AUTHORED = "inertia not authored in USD; PhysX derived it from the colliders"
CHECK_STEPS = 5                      # 시작 확인: 이만큼 돌린 뒤 각속도와 질량 중심을 봅니다
OMEGA_TOL = 0.02                     # [제안] 넣은 각속도와 2% 넘게 다르면 멈춤
AXIS_COS_MIN = 0.97                  # [제안] 축 방향이 약 14° 넘게 다르면 멈춤 (관성이 틀린 에셋도 0.01초에는 이보다 덜 벗어남)
COM_SPEED_TOL = 0.002                # [제안] m/s. 질량 중심이 이보다 빨리 움직이면 중력이나 속도 설정 오류


# ---------------------------------------------------------------- 형상 → 관성 (밀도 1)

def mesh_props(points, tris):
    """닫힌 삼각형 메시의 (부피, 질량 중심, 질량 중심 기준 관성)."""
    p = np.asarray(points, float)
    ref = p.mean(0)
    a, b, c = (p[np.asarray(tris)[:, i]] - ref for i in range(3))
    v = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6
    vol = v.sum()
    if abs(vol) < 1e-15:
        raise ValueError("부피가 0 인 충돌 형상입니다")
    com = (v[:, None] * (a + b + c)).sum(0) / 4 / vol
    s = a + b + c
    second = sum(np.einsum("n,ni,nj->ij", v, q, q) for q in (a, b, c, s)) / 20
    second -= vol * np.outer(com, com)
    if vol < 0:                                          # 면이 안쪽을 보는 메시
        vol, second = -vol, -second
    return float(vol), com + ref, np.trace(second) * np.eye(3) - second


def hull_props(points):
    from scipy.spatial import ConvexHull
    p = np.asarray(points, float)
    h = ConvexHull(p)
    tris, inside = h.simplices.copy(), p[h.vertices].mean(0)
    a, b, c = (p[tris[:, i]] for i in range(3))
    flip = np.einsum("ij,ij->i", np.cross(b - a, c - a), a - inside) < 0
    tris[flip] = tris[flip][:, [0, 2, 1]]
    return mesh_props(p, tris)


def combine(solids):
    """여러 조각을 균일 밀도로 합친 dict(com, moments 오름차순, axes 열 = 주축, volume)."""
    v = np.array([s[0] for s in solids])
    com = sum(s[0] * s[1] for s in solids) / v.sum()
    total = np.zeros((3, 3))
    for vol, c, inertia in solids:
        d = c - com
        total += inertia + vol * (d @ d * np.eye(3) - np.outer(d, d))
    moments, axes = np.linalg.eigh(total)
    return dict(com=com, moments=moments, axes=axes, volume=float(v.sum()))


def role_and_expectation(moments, k, degenerate_pct):
    """k 번째(0,1,2) 주축의 이름과, 회전이 유지되어야 하는지. MuJoCo tests/spin.py 와 같음."""
    near = lambda a, b: abs(a - b) / max(a, b, 1e-30) * 100 < degenerate_pct   # noqa: E731
    if near(moments[0], moments[1]) and near(moments[1], moments[2]):
        return "isotropic", 1
    names = ("min", "mid", "max")
    twins = [names[j] for j in range(3) if j != k and near(moments[k], moments[j])]
    return (f"{names[k]}={twins[0]}", "undefined") if twins else (names[k], 0 if k == 1 else 1)


def spin_start(axis, seed, tcfg, perturb):
    """회전축 흔들기. 난수 순서까지 MuJoCo tests/spin.py 와 같아 같은 축이면 같은 값이 나옵니다.

    반환: (각속도 rad/s (body 좌표), 수평 흔들기 m, 기록할 값)
    """
    rng = np.random.default_rng(seed)
    tilt = np.radians(perturb["tilt_deg"])
    ang, phi = rng.uniform(-tilt, tilt), rng.uniform(0, 2 * np.pi)
    axis = np.asarray(axis, float)
    e1 = np.cross(axis, [1.0, 0, 0] if abs(axis[0]) < 0.9 else [0, 1.0, 0])
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(axis, e1)
    direction = np.cos(ang) * axis + np.sin(ang) * (np.cos(phi) * e1 + np.sin(phi) * e2)
    pos = perturb["pos_mm"] / 1000
    dxy = rng.uniform(-pos, pos, size=2)
    return 2 * np.pi * tcfg["omega_rev_s"] * direction, dxy, dict(
        axis_tilt_deg=float(np.degrees(ang)), axis_phi_deg=float(np.degrees(phi)),
        dx_mm=float(dxy[0] * 1000), dy_mm=float(dxy[1] * 1000))


def axis_angle_deg(a, b):
    """두 축 사이 각도 (방향 무시, 0~90°)."""
    c = abs(float(np.dot(a, b)) / (np.linalg.norm(a) * np.linalg.norm(b)))
    return float(np.degrees(np.arccos(min(1.0, c))))


def compare_declared(geo, declared, k, mass):
    """파일 관성과 형상 관성 비교 (원인 설명용, 판정에 쓰지 않음). 파일에 관성이 없으면 nan."""
    if declared is None:
        return float("nan"), float("nan")
    axis = geo["axes"][:, k]
    moments, axes = np.linalg.eigh(declared)
    return axis_angle_deg(axes[:, k], axis), float(axis @ declared @ axis / (geo["moments"][k] * mass / geo["volume"]))


# ---------------------------------------------------------------- 시작 확인과 지표

def check_start(first, now, omega_world):
    """설정이 실제로 먹었는지 확인합니다. 어긋난 채 끝까지 돌면 조용히 틀린 결과가 되므로 여기서 멈춥니다."""
    turned = qmul(now["quat"], qconj(first["quat"]))
    angle = 2 * np.arctan2(np.linalg.norm(turned[1:]), abs(turned[0]))
    elapsed = now["t"] - first["t"]
    want = float(np.linalg.norm(omega_world))
    got = float(angle / elapsed)
    if abs(got / want - 1) > OMEGA_TOL:
        raise RuntimeError(f"넣은 각속도와 다릅니다: {got:.3f} rad/s, 예상 {want:.3f} rad/s")
    axis = turned[1:] * (1 if turned[0] >= 0 else -1)
    if float(axis @ omega_world) < AXIS_COS_MIN * np.linalg.norm(axis) * want:
        raise RuntimeError("회전축 방향이 넣은 값과 다릅니다. 각속도의 기준 좌표를 확인하세요")
    speed = float(np.linalg.norm(now["com"] - first["com"]) / elapsed)
    if speed > COM_SPEED_TOL:
        raise RuntimeError(f"질량 중심이 {speed * 1000:.1f} mm/s 로 움직입니다. 중력이 꺼졌는지, 속도 기준점이 질량 중심인지 확인하세요")
    return dict(omega_measured_rad_s=got, omega_requested_rad_s=want, com_speed_mm_s=speed * 1000)


def deviation_metrics(t, dev, flag_deg):
    """축 이탈 지표 3개. 이름과 정의는 MuJoCo tests/spin.py 와 같음."""
    t, dev = np.asarray(t, float), np.asarray(dev, float)
    over = np.where(dev > flag_deg)[0]
    return [("axis_dev_max_deg", float(dev.max()), "deg"),
            ("axis_dev_final_deg", float(dev[t >= t[-1] - 1.0].mean()), "deg"),
            ("t_dev_10deg_s", float(t[over[0]]) if len(over) else float("nan"), "s")]


# ---------------------------------------------------------------- USD 읽기

def _frame(cache, prim):
    m = np.array(cache.GetLocalToWorldTransform(prim), float)
    scale = np.linalg.norm(m[:3, :3], axis=1)
    return m, m[3, :3], (m[:3, :3] / scale[:, None]).T, scale


def authored_inertia(body):
    """USD 에 적힌 관성 행렬 (body 좌표, kg m2). 적혀 있지 않으면 None: PhysX 가 충돌 형상으로 계산합니다."""
    from pxr import UsdGeom, UsdPhysics
    if not body.HasAPI(UsdPhysics.MassAPI):
        return None
    api = UsdPhysics.MassAPI(body)
    d, q = api.GetDiagonalInertiaAttr().Get(), api.GetPrincipalAxesAttr().Get()
    if d is None or min(d) <= 0:
        return None
    scale = _frame(UsdGeom.XformCache(), body)[3]
    if not np.allclose(scale, 1, atol=1e-4):
        raise ValueError(f"크기(scale)가 1 이 아닌 강체의 관성은 비교하지 않습니다: {scale.tolist()}")
    q = np.array([q.GetReal(), *q.GetImaginary()], float) if q is not None else np.array([1.0, 0, 0, 0])
    if np.linalg.norm(q) < 1e-6:                         # USD 기본값 (0,0,0,0) = 지정 안 함
        q = np.array([1.0, 0, 0, 0])
    w, x, y, z = q / np.linalg.norm(q)
    r = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                  [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                  [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])
    return r @ np.diag(np.array(d, float)) @ r.T


def _round_points(prim):
    """둥근 기본 도형을 볼록 껍질용 점으로 (prim 좌표)."""
    from pxr import UsdGeom
    ring = [(np.cos(a), np.sin(a)) for a in np.linspace(0, 2 * np.pi, SEGMENTS, endpoint=False)]
    cls = next(c for c in (UsdGeom.Capsule, UsdGeom.Cylinder, UsdGeom.Cone) if prim.IsA(c))
    g = cls(prim)
    r, h, axis = float(g.GetRadiusAttr().Get()), float(g.GetHeightAttr().Get()), "XYZ".index(str(g.GetAxisAttr().Get()))
    if cls is UsdGeom.Cylinder:
        pts = [(x * r, y * r, z) for x, y in ring for z in (-h / 2, h / 2)]
    elif cls is UsdGeom.Cone:
        pts = [(x * r, y * r, -h / 2) for x, y in ring] + [(0, 0, h / 2)]
    else:
        lat = np.linspace(0, np.pi / 2, SEGMENTS // 4 + 1)
        pts = [(x * r * np.cos(b), y * r * np.cos(b), s * (h / 2 + r * np.sin(b)))
               for x, y in ring for b in lat for s in (-1, 1)]
    return np.roll(np.array(pts, float), axis + 1, axis=1)


def usd_solids(stage, body, colliders):
    """충돌 형상마다 (부피, 질량 중심, 관성), body 좌표. 메시는 볼록 껍질로 봅니다.

    PhysX 는 움직이는 강체의 충돌 메시를 볼록 껍질이나 볼록 분해로 바꿔 씁니다. 분해 결과는 파일에 없으므로
    convexDecomposition 과 sdf 는 닫힌 메시일 때 메시 자체의 부피를 쓰고, 나머지는 볼록 껍질을 씁니다.
    """
    from pxr import Usd, UsdGeom, UsdPhysics
    cache = UsdGeom.XformCache()
    _, bp, br, _ = _frame(cache, body)
    out = []
    for collider in colliders:
        approx = UsdPhysics.MeshCollisionAPI(collider).GetApproximationAttr().Get() if collider.HasAPI(
            UsdPhysics.MeshCollisionAPI) else None
        for prim in Usd.PrimRange(collider, Usd.TraverseInstanceProxies()):
            if not prim.IsA(UsdGeom.Gprim):
                continue
            m = _frame(cache, prim)[0]
            to_body = lambda pts, m=m: (np.asarray(pts, float) @ m[:3, :3] + m[3, :3] - bp) @ br   # noqa: E731
            if prim.IsA(UsdGeom.Mesh):
                mesh = UsdGeom.Mesh(prim)
                pts = to_body(mesh.GetPointsAttr().Get())
                tris = _triangles(mesh)
                if str(approx) in ("convexDecomposition", "sdf") and _closed(pts, tris):
                    out.append(mesh_props(pts, tris))
                else:
                    out.append(hull_props(pts))
            elif prim.IsA(UsdGeom.Cube):
                s = float(UsdGeom.Cube(prim).GetSizeAttr().Get()) / 2
                out.append(hull_props(to_body([(x, y, z) for x in (-s, s) for y in (-s, s) for z in (-s, s)])))
            elif prim.IsA(UsdGeom.Sphere):
                r = float(UsdGeom.Sphere(prim).GetRadiusAttr().Get()) * float(np.linalg.norm(m[0, :3]))
                vol = 4 / 3 * np.pi * r ** 3
                out.append((vol, to_body([(0, 0, 0)])[0], 0.4 * vol * r * r * np.eye(3)))
            elif any(prim.IsA(c) for c in (UsdGeom.Capsule, UsdGeom.Cylinder, UsdGeom.Cone)):
                out.append(hull_props(to_body(_round_points(prim))))
            else:
                raise ValueError(f"관성을 계산할 수 없는 충돌 형상입니다: {prim.GetTypeName()} {prim.GetPath()}")
    if not out:
        raise ValueError("관성을 계산할 충돌 형상이 없습니다")
    return out


def _triangles(mesh):
    counts, idx, tris, at = mesh.GetFaceVertexCountsAttr().Get(), mesh.GetFaceVertexIndicesAttr().Get(), [], 0
    for n in counts:
        tris += [(idx[at], idx[at + i], idx[at + i + 1]) for i in range(1, n - 1)]
        at += n
    return np.array(tris, int).reshape(-1, 3)


def _closed(points, tris):
    """모든 모서리가 두 면에 한 번씩 쓰이면 닫힌 메시. UV 이음매로 갈라진 같은 자리 점은 하나로 봅니다."""
    _, inv = np.unique(np.round(points, 7), axis=0, return_inverse=True)
    t = inv.reshape(-1)[tris]
    e = np.sort(np.concatenate([t[:, [0, 1]], t[:, [1, 2]], t[:, [2, 0]]]), axis=1)
    return bool(len(t)) and bool((np.unique(e, axis=0, return_counts=True)[1] == 2).all())
