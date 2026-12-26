"""강체 자세 저장과 정적 재생의 오프라인 회귀 검사."""
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.geometry import com_world
from replay import read_recording, render_run
from result_writer import Writer
from runner import SPECS, run_job


class ReplayTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.writer = Writer(ROOT / "conditions.yaml", date="20261227", root=self.root / "physics")
        self.asset = dict(asset_id="D00048", usd_path="asset.usd")
        self.job = dict(test="drop", condition="base", seed=0, isaac_only=True, ccfg={})
        self.sha = "a" * 64
        cond = self.writer.cond
        spec = SPECS["drop"](cond["tests"]["drop"], cond["common"])
        spec.max_time_s = Mock(return_value=0.04)
        scene = SimpleNamespace(body_path="/World/Asset/part_00", materials={}, surface_combine={},
                    colliders=[], colliders_without_material=0, inertia=None, mass=2.4,
                    com_local=np.array([0., 0., 0.085]), reset=Mock(), bbox_diag_m=lambda: 0.2,
                    lowest_z=lambda *args: 0., energy=lambda s: 1., steps=0)
        scene.step = lambda: setattr(scene, "steps", scene.steps + 1)
        def place(origin, q):
            scene.origin = origin.copy()
            scene.quat = q.copy()
        scene.place = place
        def sample():
            scene.origin[2] = 1. - scene.steps * .002
            return dict(t=scene.steps * .002, origin=scene.origin, quat=scene.quat,
                        com=com_world(scene.origin, scene.quat, scene.com_local),
                        v=np.zeros(3), w=np.zeros(3), contact_N=0., on_floor=0, ncon=0, max_pen_mm=0.)
        scene.sample = sample
        status, self.source = run_job(scene, spec, self.job, self.writer, self.asset, self.sha, cond, False)
        self.assertEqual(status, "unsettled")
        self.destination = Writer(ROOT / "conditions.yaml", date="20261227", root=self.root / "replay")

    def recording(self):
        return read_recording(self.writer.root, self.destination, self.job, self.asset, self.sha)

    def test_replay_uses_copied_origins_and_original_sample_times(self):
        target, meta, poses = self.recording()
        self.assertEqual(poses.shape, (20, 8))
        self.assertAlmostEqual(poses[0, 3], 1.)
        self.assertAlmostEqual(poses[-1, 3], .962)
        scene = SimpleNamespace(corners_body=np.zeros((1, 3)), _setup_camera=Mock(), stop_camera=Mock(),
                                _read_frame=Mock(return_value=np.zeros((2, 3, 3), dtype=np.uint8)))
        place, verify = Mock(), Mock()
        render_run(scene, target, meta, poses, dict(width=3, height=2, fps=60), place, verify)
        result = json.loads((target / "replay.json").read_text())
        self.assertEqual(result["kind"], "derived_pose_replay")
        self.assertEqual([frame["sample"] for frame in result["frames"]], [0, 9, 17])
        self.assertEqual(len(list((target / "frames_visual").glob("*.png"))), 3)
        self.assertEqual(verify.call_count, 6)
        self.assertFalse((target / "summary.csv").exists())

    def test_failure_preserves_physics_and_does_not_mark_replay_complete(self):
        target, meta, poses = self.recording()
        before = {p.name:p.read_bytes() for p in self.source.iterdir()}
        scene = SimpleNamespace(corners_body=np.zeros((1, 3)), _setup_camera=Mock(), stop_camera=Mock(),
                                _read_frame=Mock(side_effect=RuntimeError("camera failure")))
        with self.assertRaisesRegex(RuntimeError, "camera failure"):
            render_run(scene, target, meta, poses, dict(width=3, height=2, fps=60), Mock(), Mock())
        scene.stop_camera.assert_called_once()
        self.assertEqual(before, {p.name:p.read_bytes() for p in self.source.iterdir()})
        self.assertFalse((target / "replay.json").exists())

    def test_rejects_modified_pose_and_same_output_path(self):
        with self.assertRaises(ValueError):
            read_recording(self.writer.root, self.writer, self.job, self.asset, self.sha)
        path = self.source / "body_poses.npz"
        path.write_bytes(path.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.recording()


if __name__ == "__main__":
    unittest.main()
