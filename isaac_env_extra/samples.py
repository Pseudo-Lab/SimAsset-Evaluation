"""답을 아는 시험용 에셋을 만듭니다 (pxr 만 씀). 정상과 일부러 망가뜨린 것을 짝으로 둡니다.

  python3 samples.py ~/extra_samples
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from pxr import Gf, Sdf, Usd, UsdGeom, UsdPhysics

from scenes import write_mesh


def _new(path):
    st = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    st.SetDefaultPrim(UsdGeom.Xform.Define(st, "/Asset").GetPrim())
    return st


def _part(st, name, pos, boxes, mass, collide=True):
    x = UsdGeom.Xform.Define(st, f"/Asset/{name}")
    x.AddTranslateOp().Set(Gf.Vec3d(*pos))
    UsdPhysics.RigidBodyAPI.Apply(x.GetPrim())
    UsdPhysics.MassAPI.Apply(x.GetPrim()).CreateMassAttr(mass)
    for i, (c, s) in enumerate(boxes):
        b = UsdGeom.Cube.Define(st, f"/Asset/{name}/box{i}")
        b.CreateSizeAttr(1.0)
        b.AddTranslateOp().Set(Gf.Vec3d(*c))
        b.AddScaleOp().Set(Gf.Vec3f(*s))
        if collide:
            UsdPhysics.CollisionAPI.Apply(b.GetPrim())
    return x


def _joint(st, cls, name, a, b, pa, pb, axis, lo, hi):
    j = cls.Define(st, f"/Asset/{name}")
    if a:
        j.CreateBody0Rel().SetTargets([f"/Asset/{a}"])
    j.CreateBody1Rel().SetTargets([f"/Asset/{b}"])
    j.CreateLocalPos0Attr(Gf.Vec3f(*pa))
    j.CreateLocalPos1Attr(Gf.Vec3f(*pb))
    if axis:
        j.CreateAxisAttr(axis)
    if lo is not None:
        j.CreateLowerLimitAttr(lo)
        j.CreateUpperLimitAttr(hi)
    return j


CASE = [((0, 0, -0.095), (0.30, 0.30, 0.01)), ((0, 0, 0.095), (0.30, 0.30, 0.01)),
        ((-0.145, 0, 0), (0.01, 0.30, 0.18)), ((0.145, 0, 0), (0.01, 0.30, 0.18)), ((0, 0.145, 0), (0.28, 0.01, 0.18))]


def drawer(path, blocked=False, held=True, shift=0.0, opened=0.0):
    """서랍. 레일 0~200 mm. opened: 이만큼 열린 채 저장한 파일 (m). shift: 관절 위치를 옆으로 어긋나게 적은 파일 (m). blocked: 60 mm 앞에 판이 있어 끝까지 못 나옴. held: 세상에 고정된 채 내보낸 파일."""
    st = _new(path)
    UsdPhysics.ArticulationRootAPI.Apply(st.GetPrimAtPath("/Asset"))
    boxes = CASE + ([((0, -0.21, 0), (0.30, 0.02, 0.19))] if blocked else [])
    _part(st, "case", (0, 0, 0.1), boxes, 4.0)
    _part(st, "tray", (0, -opened, 0.1), [((0, -0.01, 0), (0.26, 0.26, 0.14))], 1.0)
    _joint(st, UsdPhysics.PrismaticJoint, "rail", "case", "tray", (shift, 0, 0), (0, 0, 0), "Y", -0.2, 0.0)
    if held:
        _joint(st, UsdPhysics.FixedJoint, "world_fixed", None, "case", (0, 0, 0.1), (0, 0, 0), None, None, None)
    st.Save()


def chain(path, n=10):
    """호스. 20 mm 토막을 회전만 자유로운 관절로 이음 (TRINIX 호스·케이블과 같은 구성)."""
    st = _new(path)
    UsdPhysics.ArticulationRootAPI.Apply(_part(st, "seg0", (0, 0, 0.05), [((0.01, 0, 0), (0.016, 0.016, 0.016))], 0.02).GetPrim())
    for i in range(1, n):
        _part(st, f"seg{i}", (0.02 * i, 0, 0.05), [((0.01, 0, 0), (0.016, 0.016, 0.016))], 0.02)
        j = _joint(st, UsdPhysics.Joint, f"link{i}", f"seg{i - 1}", f"seg{i}", (0.02, 0, 0), (0, 0, 0), None, None, None)
        for a in ("transX", "transY", "transZ"):
            lim = UsdPhysics.LimitAPI.Apply(j.GetPrim(), a)
            lim.CreateLowAttr(1.0)                       # 낮은 값 > 높은 값 = 잠긴 축
            lim.CreateHighAttr(-1.0)
    st.Save()


def bucket(path, unlimited=False, friction=0.0):
    """양동이. 손잡이가 회전 관절이고 충돌 형상이 없음 (TRINIX n00588 과 같은 구성)."""
    st = _new(path)
    _part(st, "pail", (0, 0, 0.1), [((0, 0, 0), (0.2, 0.2, 0.2))], 0.8)
    _part(st, "handle", (0, 0, 0.2), [((0, 0, 0.1), (0.2, 0.01, 0.01))], 0.05, collide=False)
    _joint(st, UsdPhysics.RevoluteJoint, "hinge", "pail", "handle", (0, 0, 0.1), (0, 0, 0), "X",
           *((None, None) if unlimited else (-90.0, 90.0)))
    if friction:
        UsdPhysics.ArticulationRootAPI.Apply(st.GetPrimAtPath("/Asset"))
        j = st.GetPrimAtPath("/Asset/hinge")
        j.AddAppliedSchema("PhysxJointAxisAPI:angular")
        for k in ("static", "dynamic"):
            j.CreateAttribute(f"physxJointAxis:angular:{k}FrictionEffort", Sdf.ValueTypeNames.Float).Set(friction)
    st.Save()


def jar(path, sunk=0.0):
    """뚜껑이 관절 없이 얹힌 통. sunk: 뚜껑이 몸통 속에 이만큼 박힌 파일 (m)."""
    st = _new(path)
    _part(st, "body", (0, 0, 0.05), [((0, 0, 0), (0.1, 0.1, 0.1))], 0.5)
    _part(st, "lid", (0, 0, 0.106 - sunk), [((0, 0, 0), (0.1, 0.1, 0.01))], 0.1)
    st.Save()


def tray(path, swapped=False):
    """본체 관성을 적은 납작한 통. swapped: 최소축과 중간축의 값을 바꿔 적어 최소축 회전이 뒤집혀야 하는 파일."""
    st, (x, y, z), mass = _new(path), (0.16, 0.10, 0.04), 0.6
    body = _part(st, "base", (0, 0, 0.02), [((0, 0, 0), (x, y, z))], mass)
    _part(st, "lid", (0, 0, 0.0455), [((0, 0, 0), (x, y, 0.01))], 0.1)
    i = [mass / 12 * v for v in (y * y + z * z, x * x + z * z, x * x + y * y)]
    api = UsdPhysics.MassAPI(body.GetPrim())
    api.CreateDiagonalInertiaAttr(Gf.Vec3f(*([i[1], i[0], i[2]] if swapped else i)))
    api.CreatePrincipalAxesAttr(Gf.Quatf(1, 0, 0, 0))
    api.CreateCenterOfMassAttr(Gf.Vec3f(0, 0, 0))
    st.Save()


def cloth(path, n=20, size=0.4):
    st = _new(path)
    g = np.linspace(-size / 2, size / 2, n + 1)
    pts = [(x, y, 0) for y in g for x in g]
    tris = [t for j in range(n) for i in range(n) for a in [j * (n + 1) + i]
            for t in ((a, a + 1, a + n + 2), (a, a + n + 2, a + n + 1))]
    write_mesh(st, "/Asset/mesh", pts, np.array(tris))
    st.Save()


def sponge(path, size=(0.12, 0.08, 0.04), n=6, open_top=False):
    """닫힌 상자 메시. open_top 은 윗면이 뚫려 속을 채울 수 없는 파일."""
    st = _new(path)
    pts, tris = [], []
    for a in range(3):
        for s in (-1, 1):
            if open_top and a == 2 and s == 1:
                continue
            u, v = (a + 1) % 3, (a + 2) % 3
            base = len(pts)
            for j in range(n + 1):
                for i in range(n + 1):
                    p = np.zeros(3)
                    p[a], p[u], p[v] = s / 2, i / n - 0.5, j / n - 0.5
                    pts.append(p * size)
            for j in range(n):
                for i in range(n):
                    q = base + j * (n + 1) + i
                    for t in ((q, q + 1, q + n + 2), (q, q + n + 2, q + n + 1)):
                        tris.append(t if s > 0 else t[::-1])
    write_mesh(st, "/Asset/mesh", pts, np.array(tris))
    st.Save()


CSV = """asset_id,usd_path,kind,mesh_prim,youngs_pa,poisson,density,thickness_m,friction,spin_body,note
drawer,drawer.usda,parts,,,,,,,,정상 서랍
drawer_blocked,drawer_blocked.usda,parts,,,,,,,,60 mm 앞이 막힌 서랍
drawer_shifted,drawer_shifted.usda,parts,,,,,,,,관절 위치가 30 mm 어긋난 서랍
bucket,bucket.usda,parts,,,,,,,pail,손잡이에 충돌 형상 없음
bucket_unlimited,bucket_unlimited.usda,parts,,,,,,,,손잡이 각도 한계 없음
jar,jar.usda,parts,,,,,,,body,뚜껑이 얹힌 통
drawer_open,drawer_open.usda,parts,,,,,,,,50 mm 열린 채 저장된 서랍
bucket_stiff,bucket_stiff.usda,parts,,,,,,,,손잡이 관절 마찰이 큼
jar_sunk,jar_sunk.usda,parts,,,,,,,,뚜껑이 몸통에 3 mm 박힌 통
chain,chain.usda,parts,,,,,,,,토막을 이은 호스
cloth,cloth.usda,surface,,1e6,0.3,300,0.002,0.5,,천
sponge,sponge.usda,volume,,2e4,0.3,100,,0.6,,스펀지
tray,tray.usda,parts,,,,,,,base,뚜껑이 얹힌 납작한 통. 본체 관성이 맞음
tray_swapped,tray_swapped.usda,parts,,,,,,,base,본체의 최소·중간 관성을 바꿔 적음
"""


def make_all(folder):
    d = Path(folder)
    d.mkdir(parents=True, exist_ok=True)
    drawer(d / "drawer.usda")
    drawer(d / "drawer_blocked.usda", blocked=True)
    drawer(d / "drawer_shifted.usda", shift=0.03)
    bucket(d / "bucket.usda")
    bucket(d / "bucket_unlimited.usda", unlimited=True)
    jar(d / "jar.usda")
    drawer(d / "drawer_open.usda", opened=0.05)
    bucket(d / "bucket_stiff.usda", friction=0.5)
    jar(d / "jar_sunk.usda", sunk=0.004)
    chain(d / "chain.usda")
    tray(d / "tray.usda")
    tray(d / "tray_swapped.usda", swapped=True)
    cloth(d / "cloth.usda")
    sponge(d / "sponge.usda")
    (d / "assets_extra.csv").write_text(CSV, encoding="utf-8")
    return d


if __name__ == "__main__":
    print(make_all(sys.argv[1]))
