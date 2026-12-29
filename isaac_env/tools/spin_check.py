"""회전 검사 실행 흐름 점검: Isaac 장면 대신 CPU 용 PhysX(ovphysx)를 runner.run_spin_job 에 끼웁니다 (GPU 불필요)

    pip install mujoco==4.0.1 usd-core scipy pyyaml ovphysx==0.8.1.45833638316 physx-usd-schemas newton-usd-schemas
    python3 isaac_env/tools/spin_check.py simasset_env <결과를 둘 빈 폴더> [Isaac 단독으로 돌릴 usd 파일 ...]

MuJoCo 원본 검사로 정상 블록과 관성을 틀리게 적은 블록 2종을 돌리고, 같은 상자를 USD 로 만들어 PhysX 로 다시 돌립니다.
90° 초과 여부가 모두 같아야 합니다. Isaac Sim 의 API 자체(set_velocities 단위 등)는 확인하지 못합니다.
"""
import csv
import hashlib
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parents[1]
BLOCKS = ("block_mu03", "block_rotinertia", "block_swapinertia")
FLAG_DEG = 90.0                      # 루브릭 v2 axis_deviation


def box_usd(path, half, mass, com, diag, quat, authored=True):
    from pxr import Gf, Usd, UsdGeom, UsdPhysics
    st = Usd.Stage.CreateNew(str(path))
    UsdGeom.SetStageMetersPerUnit(st, 1.0)
    UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
    root = UsdGeom.Xform.Define(st, "/Asset")
    st.SetDefaultPrim(root.GetPrim())
    body = UsdGeom.Xform.Define(st, "/Asset/body").GetPrim()
    UsdPhysics.RigidBodyAPI.Apply(body)
    m = UsdPhysics.MassAPI.Apply(body)
    m.CreateMassAttr(float(mass))
    m.CreateCenterOfMassAttr(Gf.Vec3f(*map(float, com)))
    if authored:
        m.CreateDiagonalInertiaAttr(Gf.Vec3f(*map(float, diag)))
        m.CreatePrincipalAxesAttr(Gf.Quatf(float(quat[0]), *map(float, quat[1:])))
    box = UsdGeom.Cube.Define(st, "/Asset/body/box")
    box.CreateSizeAttr(1.0)
    box.AddScaleOp().Set(Gf.Vec3f(*(2 * float(h) for h in half)))
    UsdPhysics.CollisionAPI.Apply(box.GetPrim())
    st.Save()


class Physx:
    """ovphysx 는 한 프로세스에 하나만 만듭니다."""

    def __init__(self):
        import ovphysx
        import ovstage
        from ovphysx.population import physics_population_descs
        from ovphysx.samples.python_samples.schema_support import physx_schema_paths
        ovphysx.PhysX.set_cpu_mode(True)
        ovstage.population.register_usd_schemas([*map(str, physx_schema_paths()), str(ovphysx.newton_schema_root())])
        self.ov, self.descs, self.px, self.n = ovstage, physics_population_descs, ovphysx.PhysX(), 0

    def open(self, usd, body):
        from ovphysx.types import TensorType
        self.n += 1
        stage = self.ov.Stage(f"spin-{self.n}")
        self.ov.population.open_usd_with_desc(stage, str(usd), ordinal=1, time=self.ov.population.DEFAULT_TIME,
                                              descs=self.descs(rendering=True))
        stage.advance_write_floor(ordinal=1).wait()
        self.px.wait_task(self.px.attach_ovstage(stage, read_ordinal=1))
        return stage, self.px.create_tensor_binding(prim_paths=[body], tensor_type=TensorType.RIGID_BODY_POSE)

    def close(self, stage, binding):
        binding.destroy()
        self.px.wait_task(self.px.detach_ovstage())
        stage.destroy()


def cpu_scene(physx, usd, cond, work):
    """isaac_scene.Scene 의 USD 읽기 코드를 그대로 쓰고 물리만 ovphysx 로 바꾼 장면."""
    from pxr import Gf, Usd, UsdGeom, UsdPhysics

    from common.geometry import angvel_from_quats, com_world, qnorm
    from common.isaac_scene import Scene

    class CpuScene(Scene):
        def __init__(self):
            st = self.stage = Usd.Stage.CreateInMemory()
            UsdGeom.SetStageMetersPerUnit(st, 1.0)
            UsdGeom.SetStageUpAxis(st, UsdGeom.Tokens.z)
            UsdPhysics.SetStageKilogramsPerUnit(st, 1.0)
            st.SetDefaultPrim(UsdGeom.Xform.Define(st, "/World").GetPrim())
            UsdPhysics.Scene.Define(st, "/World/Physics").CreateGravityDirectionAttr(Gf.Vec3f(0, 0, -1))
            UsdGeom.Xform.Define(st, "/World/Asset").GetPrim().GetReferences().AddReference(str(Path(usd).resolve()))
            bodies = [p for p in st.Traverse() if p.HasAPI(UsdPhysics.RigidBodyAPI)]
            if len(bodies) != 1:
                raise SystemExit(f"강체가 {len(bodies)}개인 파일입니다. isaac_env_extra 로 돌리세요: {usd}")
            self.body_path = str(bodies[0].GetPath())
            self.colliders = [p for p in Usd.PrimRange(bodies[0], Usd.TraverseInstanceProxies())
                              if p.HasAPI(UsdPhysics.CollisionAPI)]
            self.materials, self.dt, self.live, self.inertia = {}, cond["common"]["physics_dt"], None, None
            self.corners_body = self._collider_corners_body()
            mass = UsdPhysics.MassAPI(bodies[0])
            value, com, geo = mass.GetMassAttr().Get(), mass.GetCenterOfMassAttr().Get(), self.geometric_inertia()
            # 질량이나 무게중심이 없는 파일은 이 점검에서만 형상으로 채웁니다. Isaac 에서는 엔진이 계산한 값을 읽습니다
            self.mass = float(value) if value else geo["volume"] * float(mass.GetDensityAttr().Get() or 1000.0)
            self.com_local = np.array(com, float) if com is not None and np.all(np.isfinite(com)) else geo["com"]
            self.op = UsdGeom.Xformable(bodies[0]).MakeMatrixXform()
            UsdGeom.Xformable(bodies[0]).SetResetXformStack(True)

        def reset(self):
            self.finish()
            UsdPhysics.Scene(self.stage.GetPrimAtPath("/World/Physics")).CreateGravityMagnitudeAttr(abs(self.g))

        def place(self, origin, q):
            m = Gf.Matrix4d().SetRotate(Gf.Quatd(float(q[0]), *map(float, q[1:])))
            self.op.Set(m.SetTranslateOnly(Gf.Vec3d(*map(float, origin))))
            self.pose, self._prev, self.steps = (np.array(origin, float), qnorm(q)), None, 0

        def set_spin(self, omega_world):
            from common.geometry import qconj, rotate
            body = UsdPhysics.RigidBodyAPI(self.stage.GetPrimAtPath(self.body_path))
            local = rotate(qconj(self.pose[1]), omega_world)     # USD 는 강체 좌표, 도 단위
            body.CreateAngularVelocityAttr(Gf.Vec3f(*map(float, np.degrees(local))))
            body.CreateVelocityAttr(Gf.Vec3f(0, 0, 0))
            path = work / f"scene_{physx.n + 1}.usda"
            self.stage.Flatten().Export(str(path))
            self.live = physx.open(path, self.body_path)
            self.buf = np.zeros(self.live[1].shape, np.float32)

        def step(self):
            physx.px.step_sync(self.dt)
            self.live[1].read(self.buf)
            p = self.buf[0].astype(float)
            self.pose, self.steps = (p[:3], qnorm(p[[6, 3, 4, 5]])), self.steps + 1

        def sample(self):
            origin, q = self.pose
            com, first = com_world(origin, q, self.com_local), self._prev is None
            self._prev = dict(t=self.steps * self.dt, origin=origin.copy(), com=com, quat=q.copy(),
                              v=np.zeros(3) if first else (com - self._prev["com"]) / self.dt,
                              w=np.zeros(3) if first else angvel_from_quats(self._prev["quat"], q, self.dt),
                              on_floor=0, ncon=0, max_pen_mm=0.0)
            return self._prev

        def finish(self):
            if self.live:
                physx.close(*self.live)
                self.live = None

    return CpuScene()


def main(sim_env, out_root, *usds):
    sim_env, out_root = Path(sim_env).resolve(), Path(out_root).resolve()
    work = out_root / "usd"
    work.mkdir(parents=True)

    def drop_common():
        for k in [k for k in sys.modules if k == "common" or k.startswith("common.")]:
            del sys.modules[k]

    sys.path.insert(0, str(sim_env))
    import mujoco
    from common.config import load_config
    from tests import spin as mj
    cfg = load_config("spin")
    refs = {}
    for name in BLOCKS:
        xml = sim_env / "assets" / "samples" / f"{name}.xml"
        refs[name] = mj.run(xml, cfg, 0, out_root=out_root / "mujoco", plot=False)
        m = mujoco.MjModel.from_xml_path(str(xml))
        half = next(m.geom_size[i] for i in range(m.ngeom) if m.geom_contype[i])
        box_usd(work / f"{name}.usda", half, m.body_mass[1], m.body_ipos[1], m.body_inertia[1], m.body_iquat[1])
        if name == BLOCKS[0]:
            box_usd(work / "block_no_inertia.usda", half, m.body_mass[1], m.body_ipos[1], None, None, authored=False)
    drop_common()                                        # 두 폴더의 common 패키지 이름이 겹쳐서 갈아 끼움
    sys.path[0] = str(HERE)
    from result_writer import Writer
    from runner import plan_jobs, run_spin_job
    from tests_isaac.spin import Spin
    writer = Writer(HERE / "conditions.yaml", root=out_root / "isaac_style", date="20261229")
    cond, physx, bad = writer.cond, Physx(), 0

    def run(asset_id, usd, only, condition=None):
        asset = dict(asset_id=asset_id, usd_path=str(usd), isaac_only=int(only), mujoco_asset_id=asset_id)
        args = type("A", (), dict(seeds="0", tests=["spin"], mujoco_root=out_root / "mujoco", condition=condition))()
        jobs, missing = plan_jobs(args, cond, asset)
        assert not missing, missing
        scene, out = cpu_scene(physx, usd, cond, work), {}
        scene.prepare_spin(cond["tests"]["spin"])
        sha = hashlib.sha256(Path(usd).read_bytes()).hexdigest()
        for j in jobs:
            st, d = run_spin_job(scene, Spin(cond["tests"]["spin"], cond["common"]), j, writer, asset, sha, cond)
            with (d / "summary.csv").open(encoding="utf-8") as f:
                out[j["condition"]] = {"status": st, **{r["metric"]: r["value"] for r in csv.DictReader(f)}}
        scene.finish()
        return out

    for name in BLOCKS:
        got = {**run(name, work / f"{name}.usda", False), **run(name, work / f"{name}.usda", False, "geom_axis_mid")}
        solo = run(name + "_solo", work / f"{name}.usda", True)
        for r in refs[name]:
            a, b = float(r.metrics["axis_dev_max_deg"]), float(got[r.condition]["axis_dev_max_deg"])
            c = solo.get(r.condition)
            same = got[r.condition]["status"] == r.status and (a > FLAG_DEG) == (b > FLAG_DEG) and (
                c is None or (a > FLAG_DEG) == (float(c["axis_dev_max_deg"]) > FLAG_DEG))
            bad += not same
            print(f"{name:18s} {r.condition:14s} MuJoCo {a:6.1f}°  PhysX {b:6.1f}°  Isaac 단독 경로 "
                  f"{float(c['axis_dev_max_deg']) if c else float('nan'):6.1f}°  {'같음' if same else '다름'}")
    note = run("block_no_inertia", work / "block_no_inertia.usda", True)["geom_axis_min"].get("note")
    bad += not note
    print("관성 미기재 표시:", note or "없음")
    for usd in usds:
        for c, m in run(Path(usd).stem, usd, True).items():
            print(f"{Path(usd).stem:36s} {c:14s} {m['status']} 축 이탈 {float(m['axis_dev_max_deg']):6.1f}° "
                  f"{m['axis_role']} 기대 {m['expected_stable']} 관성비 {m['inertia_ratio']} {m.get('note', '')}")
    print("불일치:", bad)
    return bad


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(1 if main(*sys.argv[1:]) else 0)
