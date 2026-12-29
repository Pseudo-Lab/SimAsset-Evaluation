"""회전 검사 코드의 오프라인 회귀 검사 (Isaac 불필요). USD 검사는 usd-core 와 scipy 가 있을 때만 돕니다."""
import csv
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.geometry import com_world, qmul, qnorm, rotate
from common.spin_math import (NOT_AUTHORED, combine, compare_declared, mesh_props, role_and_expectation,
                              spin_start)
from result_writer import Writer, load_conditions
from runner import main, plan_jobs, run_spin_job
from tests_isaac.spin import Spin

COND = load_conditions(ROOT / "conditions.yaml")
TCFG = COND["tests"]["spin"]
HAS_USD = all(importlib.util.find_spec(m) for m in ("pxr", "scipy"))
CUBE = np.array([(x, y, z) for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
FACES = np.array([(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
                  (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)])


class RigidScene:
    """오일러 방정식을 푸는 장면. 관성이 형상과 맞는지에 따라 축이 유지되거나 벗어납니다."""
    body_path, materials, colliders, spin_settings = "/World/Asset/b", {}, [1], {}
    mass, com_local, dt, g = 1.0, np.array([0.01, 0.0, 0.02]), 0.002, 0.0

    def __init__(self, inertia, declared=True, gravity=0.0, gain=1.0):
        self.true, self.inertia = np.asarray(inertia, float), None
        self.declared, self.gravity, self.gain = declared, gravity, gain

    reset = lambda self: None                            # noqa: E731
    bbox_diag_m = lambda self: 0.2                       # noqa: E731
    collider_points_body = lambda self: np.array([[0.05, 0.05, 0.05], [-0.05, -0.05, -0.05]])  # noqa: E731
    authored_inertia = lambda self: np.diag(self.true) if self.declared else None               # noqa: E731

    def geometric_inertia(self):
        return dict(com=self.com_local, moments=np.array([1.0, 2.0, 2.6]) * 1e-3, axes=np.eye(3), volume=1.0)

    def place(self, origin, q):
        self.com, self.v, self.q, self.steps, self._prev = com_world(origin, q, self.com_local), 0.0, qnorm(q), 0, None

    def set_spin(self, omega_world):
        self.w = np.array(omega_world, float) * self.gain         # q 는 단위 자세라 body = world

    def step(self):
        for _ in range(4):
            h, i = self.dt / 4, self.true
            f = lambda w: np.cross(i * w, w) / i                   # noqa: E731
            k = self.w + h / 2 * f(self.w)
            self.w = self.w + h * f(k)
            a = np.linalg.norm(k) * h
            self.q = qnorm(qmul(self.q, np.array([np.cos(a / 2), *(np.sin(a / 2) * k / np.linalg.norm(k))])))
        self.v -= self.gravity * self.dt
        self.com = self.com + [0, 0, self.v * self.dt]
        self.steps += 1

    def sample(self):
        self._prev = dict(t=self.steps * self.dt, origin=self.com - rotate(self.q, self.com_local), com=self.com.copy(),
                          quat=self.q.copy(), v=np.zeros(3), w=rotate(self.q, getattr(self, "w", np.zeros(3))),
                          on_floor=0, ncon=0, max_pen_mm=0.0)
        return self._prev


class SpinTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.asset = dict(asset_id="X", usd_path="x.usd", isaac_only=1)

    def run_one(self, scene, condition):
        writer = Writer(ROOT / "conditions.yaml", date="20261229", root=self.root / condition)
        job = dict(test="spin", condition=condition, ccfg={}, seed=0, isaac_only=True)
        status, out = run_spin_job(scene, Spin(TCFG, COND["common"]), job, writer, self.asset, "a" * 64, COND)
        with (out / "summary.csv").open(encoding="utf-8") as f:
            return status, {r["metric"]: r["value"] for r in csv.DictReader(f)}, json.loads((out / "meta.json").read_text()), out

    def test_correct_inertia_keeps_the_axis_and_writes_all_files(self):
        for condition in ("geom_axis_min", "geom_axis_max"):
            status, m, meta, out = self.run_one(RigidScene([1e-3, 2e-3, 2.6e-3]), condition)
            self.assertEqual(status, "ok")
            self.assertLess(float(m["axis_dev_max_deg"]), 15)
            self.assertAlmostEqual(float(m["inertia_ratio"]), 1, places=6)
            self.assertLess(float(m["momentum_drift_pct"]), 0.5)
            self.assertNotIn("note", m)
            self.assertEqual(meta["gravity"], [0.0, 0.0, 0.0])
            self.assertTrue(meta["inertia_authored"])
            self.assertEqual(meta["n_steps"], 4000)
            self.assertLess(meta["com_drift_mm"], 1e-3)
            with np.load(out / "body_poses.npz") as d:
                self.assertEqual(d["poses"].shape, (4000, 8))

    def test_swapped_inertia_is_found_on_one_axis_only(self):
        # 최소·중간 값이 바뀐 파일은 최소축에서, 중간·최대 값이 바뀐 파일은 최대축에서만 드러남
        self.assertGreater(float(self.run_one(RigidScene([2e-3, 1e-3, 2.6e-3]), "geom_axis_min")[1]["axis_dev_max_deg"]), 90)
        self.assertGreater(float(self.run_one(RigidScene([1e-3, 2.6e-3, 2e-3]), "geom_axis_max")[1]["axis_dev_max_deg"]), 90)

    def test_missing_inertia_is_reported(self):
        _, m, meta, _ = self.run_one(RigidScene([1e-3, 2e-3, 2.6e-3], declared=False), "geom_axis_min")
        self.assertEqual(m["note"], NOT_AUTHORED)
        self.assertEqual(m["inertia_ratio"], "nan")
        self.assertFalse(meta["inertia_authored"])

    def test_wrong_gravity_or_velocity_units_stop_the_run(self):
        with self.assertRaisesRegex(RuntimeError, "질량 중심"):
            self.run_one(RigidScene([1e-3, 2e-3, 2.6e-3], gravity=9.81), "geom_axis_min")
        with self.assertRaisesRegex(RuntimeError, "각속도"):
            self.run_one(RigidScene([1e-3, 2e-3, 2.6e-3], gain=np.pi / 180), "geom_axis_max")

    def test_mid_axis_runs_only_when_selected(self):
        args = SimpleNamespace(seeds="0", tests=["spin"], mujoco_root=self.root, condition=None)
        self.assertEqual([j["condition"] for j in plan_jobs(args, COND, self.asset)[0]], ["geom_axis_min", "geom_axis_max"])
        args.condition = "geom_axis_mid"
        self.assertEqual([j["condition"] for j in plan_jobs(args, COND, self.asset)[0]], ["geom_axis_mid"])

    def test_incline_runs_both_directions(self):
        args = SimpleNamespace(seeds="0", tests=["incline"], mujoco_root=self.root, condition=None)
        self.assertEqual([(j["condition"], j["ccfg"]["yaw_deg"]) for j in plan_jobs(args, COND, self.asset)[0]],
                         [("base", 0.0), ("yaw90", 90.0)])

    def test_spin_must_run_alone_without_live_video(self):
        with self.assertRaisesRegex(SystemExit, "회전은 장면이"):
            main(["--asset", "X", "--tests", "settle,spin", "--no-video"])
        with self.assertRaisesRegex(SystemExit, "회전은 --no-video"):
            main(["--asset", "X", "--tests", "spin"])

    def test_box_inertia_and_degenerate_axes(self):
        vol, com, inertia = mesh_props(CUBE * [0.1, 0.06, 0.02], FACES)
        self.assertAlmostEqual(vol, 1.2e-4)
        np.testing.assert_allclose(com, [0.05, 0.03, 0.01])
        np.testing.assert_allclose(inertia, np.diag([0.06**2 + 0.02**2, 0.1**2 + 0.02**2, 0.1**2 + 0.06**2]) * vol / 12, atol=1e-15)
        geo = combine([(vol, com, inertia)])
        self.assertEqual([role_and_expectation(geo["moments"], k, 2.0) for k in range(3)], [("min", 1), ("mid", 0), ("max", 1)])
        self.assertEqual(role_and_expectation([1, 2, 2.01], 2, 2.0), ("max=mid", "undefined"))
        self.assertEqual(role_and_expectation([1, 1, 1], 0, 2.0), ("isotropic", 1))
        np.testing.assert_allclose(compare_declared(geo, inertia / vol * 0.5, 0, 0.5), (0, 1), atol=1e-6)

    def test_perturbation_matches_mujoco_for_the_same_seed(self):
        omega, dxy, info = spin_start([1.0, 0, 0], 0, TCFG, COND["common"]["perturb"])
        rng = np.random.default_rng(0)                   # MuJoCo tests/spin.py 와 같은 순서
        self.assertAlmostEqual(info["axis_tilt_deg"], rng.uniform(-2, 2))
        self.assertAlmostEqual(np.radians(info["axis_phi_deg"]), rng.uniform(0, 2 * np.pi))
        np.testing.assert_allclose(dxy, rng.uniform(-0.001, 0.001, size=2))
        self.assertAlmostEqual(np.linalg.norm(omega), 4 * np.pi)

    @unittest.skipUnless(HAS_USD, "usd-core, scipy 필요")
    def test_usd_shapes_nested_scene_and_file_inertia(self):
        from pxr import Gf, Usd, UsdGeom, UsdPhysics

        from common.spin_math import authored_inertia, usd_solids
        from common.isaac_scene import Scene
        st = Usd.Stage.CreateInMemory()
        body = UsdGeom.Xform.Define(st, "/World/Asset/b")
        body.AddTranslateOp().Set(Gf.Vec3d(3, 2, 1))
        body.AddRotateXYZOp().Set(Gf.Vec3f(10, 20, 30))
        UsdPhysics.Scene.Define(st, "/World/Asset/physicsScene")
        box, ball = UsdGeom.Cube.Define(st, "/World/Asset/b/box"), UsdGeom.Sphere.Define(st, "/World/Asset/b/ball")
        box.CreateSizeAttr(1.0)
        box.AddScaleOp().Set(Gf.Vec3f(0.1, 0.06, 0.02))
        ball.CreateRadiusAttr(0.05)
        ball.AddTranslateOp().Set(Gf.Vec3d(0, 0, 0.2))
        prim = body.GetPrim()
        (v0, c0, i0), (v1, c1, _) = usd_solids(st, prim, [box.GetPrim(), ball.GetPrim()])
        self.assertAlmostEqual(v0, 1.2e-4, places=9)
        np.testing.assert_allclose(np.diag(i0), np.array([0.004, 0.0104, 0.0136]) * v0 / 12, rtol=1e-5)
        self.assertAlmostEqual(v1, 4 / 3 * np.pi * 0.05**3, places=9)
        np.testing.assert_allclose([c0, c1], [[0, 0, 0], [0, 0, 0.2]], atol=1e-6)
        self.assertIsNone(authored_inertia(prim))
        api = UsdPhysics.MassAPI.Apply(prim)
        self.assertIsNone(authored_inertia(prim))
        api.CreateDiagonalInertiaAttr(Gf.Vec3f(1, 2, 3))
        api.CreatePrincipalAxesAttr(Gf.Quatf(np.sqrt(0.5), 0, 0, np.sqrt(0.5)))     # z 축으로 90°
        np.testing.assert_allclose(authored_inertia(prim), np.diag([2, 1, 3]), atol=1e-6)
        scene = Scene.__new__(Scene)
        scene.stage, scene.body_path = st, "/World/Asset/b"
        got = scene.prepare_spin(TCFG)
        self.assertEqual(got["disabled_physics_scenes"], ["/World/Asset/physicsScene"])
        self.assertFalse(st.GetPrimAtPath("/World/Asset/physicsScene").IsActive())
        self.assertEqual((scene.g, got["angularDamping"], got["enableGyroscopicForces"]), (0.0, 0.0, True))


if __name__ == "__main__":
    unittest.main()
