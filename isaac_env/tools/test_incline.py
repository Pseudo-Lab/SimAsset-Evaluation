"""빗면 코드의 오프라인 회귀 검사 (Isaac 불필요). USD 검사는 usd-core 가 있을 때만 돕니다."""
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import replay
from common.isaac_scene import Scene
from result_writer import load_conditions
from runner import main
from tests_isaac.incline import Incline, combined_friction, slope_axes

COND = load_conditions(ROOT / "conditions.yaml")
HAS_USD = importlib.util.find_spec("pxr") is not None


class InclineTest(unittest.TestCase):
    def scene(self, counts, starts, forces):
        scene = Scene.__new__(Scene)
        scene.contact_prims, scene.has_ramp = ("/World/Floor", "/World/Ramp"), True
        scene._filter_configured, scene._contact, scene.dt = True, dict(error=None), 0.002
        points = np.arange(18, dtype=float).reshape(6, 3)
        scene.obj = SimpleNamespace(get_contact_force_data=lambda dt: (
            np.array(forces, float).reshape(-1, 1), points, None, np.full((6, 1), -0.001),
            np.array([counts]), np.array([starts])))
        return scene, points

    def test_contacts_are_split_by_surface_and_ignore_zero_force(self):
        scene, points = self.scene([1, 3], [0, 1], [5, 0, 2, 3, 0, 0])
        self.assertEqual(scene._contacts()[0], 4)
        self.assertEqual(scene._pairs["/World/Floor"][0], 5)
        self.assertEqual(scene._pairs["/World/Ramp"][0], 5)
        np.testing.assert_array_equal(scene._pairs["/World/Ramp"][1], points[2:4])

    def test_pair_count_mismatch_is_an_error(self):
        scene, _ = self.scene([1], [0], [1, 0, 0, 0, 0, 0])
        self.assertIsNone(scene._contacts())
        self.assertIn("pair count", scene._contact["error"])

    def test_friction_combine_priority(self):
        self.assertAlmostEqual(combined_friction(0.25, 1.0, "average", "min"), 0.25)
        self.assertAlmostEqual(combined_friction(0.25, 1.0, None, "min"), 0.25)
        self.assertAlmostEqual(combined_friction(0.25, 1.0, "max", "min"), 1.0)

    def test_known_slide_recovers_dynamic_friction(self):
        spec = Incline(COND["tests"]["incline"], COND["common"])
        d, n = slope_axes(np.pi / 4)
        q = np.array([1.0, 0, 0, 0])
        scene = SimpleNamespace(colliders_without_material=0, surface_values=COND["surface_material"], materials={
            "m": dict(static_friction=0.32, dynamic_friction=0.25, friction_combine_mode="average")})
        start = -3 * d + 0.05 * n
        a = 9.81 * np.cos(np.pi / 4) * (1 - 0.25)
        rows, extra = [], []
        for i in range(400):
            t = i * 0.002
            s = dict(t=t, com=start + 0.5 * a * t * t * d, quat=q, v=a * t * d, on_ramp=1, on_ground=0, v_contact=a * t * d)
            if i == 0:
                spec.begin(scene, s, {"theta_tip_pred_deg": "30", "body_len_slope_mm": "70"})
            extra.append(spec.extra_row(s))
            rows.append([t, *(s["com"] * 1000), *q, *(s["v"] * 1000), 0, 0, 0, 1, 0])
        m = {k: v for k, v, _ in spec.analyse(rows, extra, 0.2, 0.0, None, start)}
        self.assertEqual((m["motion_mode"], m["left_ramp"], m["mode_match"]), ("sliding", 0, 1))
        self.assertAlmostEqual(m["mu_k_eff"], 0.25, places=6)
        self.assertAlmostEqual(m["accel_err_pct"], 0, places=6)

    def analyse_still(self, on_ramp, t_contact):
        """빗면에 놓은 뒤 전혀 움직이지 않은 기록. on_ramp: 빗면 접촉을 읽었는지."""
        spec = Incline(COND["tests"]["incline"], COND["common"])
        scene = SimpleNamespace(colliders_without_material=0, surface_values=COND["surface_material"], materials={
            "m": dict(static_friction=1.0, dynamic_friction=1.0, friction_combine_mode="average")})
        com, q = np.array([-1.0, 0.0, 1.0]), np.array([1.0, 0, 0, 0])
        rows, extra = [], []
        for i in range(400):
            s = dict(t=i * 0.002, com=com, quat=q, v=np.zeros(3), on_ramp=on_ramp, on_ground=0, v_contact=None)
            if i == 0:
                spec.begin(scene, s, {"theta_tip_pred_deg": "60", "body_len_slope_mm": "70"})
            extra.append(spec.extra_row(s))
            rows.append([s["t"], *(com * 1000), *q, 0, 0, 0, 0, 0, 0, 1, 0])
        return {k: v for k, v, _ in spec.analyse(rows, extra, 0.2, t_contact, 0.3, com)}

    def test_static_on_ramp_and_unidentified_surface_are_different(self):
        still = self.analyse_still(1, 0.0)
        self.assertEqual((still["motion_mode"], still["left_ramp"], still["mode_match"]), ("static", 0, 1))
        self.assertNotIn("note", still)
        # 합력은 있는데 바닥과 빗면의 접촉점이 끝까지 0개인 실행. 같은 정지 기록이라도 운동 모드를 정하지 않음
        lost = self.analyse_still(0, 0.0)
        self.assertEqual((lost["motion_mode"], lost["left_ramp"]), ("unknown", "undefined"))
        self.assertNotIn("mode_match", lost)
        self.assertIn("surface never identified", lost["note"])
        self.assertTrue(np.isnan(lost["max_tilt_on_ramp_deg"]))
        self.assertIn("no contact observed", self.analyse_still(0, None)["note"])

    def test_incline_must_run_alone_without_live_video(self):
        for extra in (["--tests", "settle,incline", "--no-video"], ["--tests", "incline"]):
            with self.assertRaisesRegex(SystemExit, "빗면은"):
                main(["--asset", "x", *extra])

    @unittest.skipUnless(HAS_USD, "usd-core 없음")
    def test_replay_ramp_and_camera(self):
        from pxr import Gf, Usd, UsdGeom
        stage = Usd.Stage.CreateInMemory()
        UsdGeom.SetStageUpAxis(stage, "Z")
        replay.static_ramp(stage, COND["tests"]["incline"])
        d, n = slope_axes(np.pi / 4)
        cache = UsdGeom.XformCache()
        box = cache.GetLocalToWorldTransform(stage.GetPrimAtPath("/World/ReplayRamp"))
        np.testing.assert_allclose(box.Transform(Gf.Vec3d(0.5, 0, 0.5)), [0, 0, 0], atol=1e-6)
        np.testing.assert_allclose(box.Transform(Gf.Vec3d(-0.5, 0, 0.5)), -5 * d, atol=1e-6)
        pts = np.array(UsdGeom.Mesh.Get(stage, "/World/ReplayRampChecker").GetPointsAttr().Get())
        self.assertEqual(len(pts), 750 * 4)
        np.testing.assert_allclose(pts @ n, 0.0002, atol=1e-6)
        path, aim = replay.follow_camera(stage)
        target = np.array([-1.0, 0.0, 1.0])
        aim(target + [0, -0.985, 0.174], target)
        view = UsdGeom.Camera.Get(stage, path).GetCamera().frustum
        ndc = view.ComputeViewMatrix() * view.ComputeProjectionMatrix()
        np.testing.assert_allclose(list(ndc.Transform(Gf.Vec3d(*target)))[:2], [0, 0], atol=1e-6)
        above, right = ndc.Transform(Gf.Vec3d(*(target + [0, 0, .05]))), ndc.Transform(Gf.Vec3d(*(target + [.05, 0, 0])))
        self.assertGreater(above[1], 0)
        self.assertGreater(right[0], 0)

    def test_follow_camera_tracks_geometry_center(self):
        poses = np.array([[i * .002, i * .01, 0, 1, 1, 0, 0, 0] for i in range(200)])
        out = replay.follow_targets(poses, np.array([0, 0, 0.1]), 0.15)
        np.testing.assert_allclose(out[0], [0, 0, 1.1])
        self.assertLess(np.linalg.norm(out[-1] - [1.99, 0, 1.1]), 0.06)

    @unittest.skipUnless(HAS_USD, "usd-core 없음")
    def test_render_run_uses_follow_camera_for_incline(self):
        from tempfile import TemporaryDirectory

        from pxr import Usd
        stage = Usd.Stage.CreateInMemory()
        poses = np.array([[i * .002, i * .001, 0, 1, 1, 0, 0, 0] for i in range(20)])
        scene = SimpleNamespace(stage=stage, corners_body=np.array([[-.05] * 3, [.05] * 3]), _setup_camera=Mock(),
                                stop_camera=Mock(), _read_frame=Mock(return_value=np.zeros((2, 3, 3), np.uint8)))
        meta = dict(test="incline", run_id="x", body_prim="/b", body_poses=dict(sha256="s"))
        with TemporaryDirectory() as tmp:
            replay.render_run(scene, Path(tmp) / "out", meta, poses, {**COND["video"], "width": 3, "height": 2}, Mock(), Mock())
            self.assertTrue((Path(tmp) / "out" / "replay.json").is_file())
        self.assertEqual(scene._setup_camera.call_args.kwargs, {"camera_path": "/World/ReplayCamera", "replay": True})


if __name__ == "__main__":
    unittest.main()
