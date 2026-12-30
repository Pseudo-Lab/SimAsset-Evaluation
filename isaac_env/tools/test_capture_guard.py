"""Isaac Sim 없이 카메라 준비·촬영 전후의 물리 상태 검사와 정리를 검증합니다."""

import json
import sys
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

ISAAC_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ISAAC_ROOT))

from common.isaac_scene import Scene
from result_writer import Writer, load_conditions
from runner import SPECS, run_job


class FakeTimeline:
    def __init__(self):
        self.playing = True
        self.time = 0.002

    def is_playing(self):
        return self.playing

    def get_current_time(self):
        return self.time

    def play(self):
        self.playing = True

    def pause(self):
        self.playing = False


class CaptureGuardTest(unittest.TestCase):
    def setUp(self):
        self.timeline = FakeTimeline()
        self.position = np.array([[0.0, 0.0, 1.0]])
        self.orientation = np.array([[1.0, 0.0, 0.0, 0.0]])
        self.velocity = np.zeros((1, 6))
        self.scene = Scene.__new__(Scene)
        self.scene.world = SimpleNamespace(current_time_step_index=1)
        self.scene.obj = SimpleNamespace(
            get_world_poses=lambda: (self.position, self.orientation),
            get_velocities=lambda: self.velocity,
        )
        self.rgb = Mock()
        self.rgb.get_data.return_value = np.full((2, 3, 4), 255, dtype=np.uint8)
        self.product = Mock()
        self.scene._camera = (self.product, self.rgb, (2, 3))

        omni = ModuleType("omni")
        omni.timeline = ModuleType("omni.timeline")
        omni.timeline.get_timeline_interface = lambda: self.timeline
        omni.replicator = ModuleType("omni.replicator")
        self.rep = ModuleType("omni.replicator.core")
        omni.replicator.core = self.rep
        self.rep.orchestrator = Mock()
        self.rep.create = Mock()
        self.rep.create.render_product.return_value = self.product
        self.rep.annotators = Mock()
        self.rep.annotators.get.return_value = self.rgb
        self.modules = {
            module.__name__: module
            for module in (omni, omni.timeline, omni.replicator, self.rep)
        }
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.dict(sys.modules, self.modules))
        temp = stack.enter_context(TemporaryDirectory())
        self.output = Path(temp)
        self.frame = self.output / "frame.png"

    @patch("common.isaac_scene._APP")
    @patch("common.isaac_scene.time.sleep")
    def test_empty_rgb_retries_same_pose(self, sleep, app):
        self.rgb.get_data.side_effect = [np.array([]), None, np.ones((2, 3, 4), dtype=np.uint8)]
        self.scene._setup_camera(None, None, 3, 2, camera_path="/World/Camera", replay=True)
        image = self.scene._read_frame(wait_s=180)
        self.assertEqual(image.shape, (2, 3, 3))
        self.assertEqual(app.update.call_count, 14)
        self.assertEqual(sleep.call_count, 2)
        self.assertEqual(self.rep.orchestrator.step.call_count, 3)
        for call in self.rep.orchestrator.step.call_args_list:
            self.assertEqual(call.kwargs["delta_time"], 0.0)
            self.assertTrue(call.kwargs["pause_timeline"])

    @patch("common.isaac_scene.time.monotonic", side_effect=[0, 180])
    def test_rgb_timeout(self, clock):
        self.rgb.get_data.return_value = np.array([])
        with self.assertRaisesRegex(RuntimeError, "RGB.*180"):
            self.scene._read_frame(wait_s=180)

    def test_bad_rgb_shape_is_not_retried(self):
        self.rgb.get_data.return_value = np.ones((2, 3, 1))
        with self.assertRaisesRegex(RuntimeError, "크기"):
            self.scene._read_frame(wait_s=180)
        self.rgb.get_data.assert_called_once()

    def test_capture_pauses_and_restores_playing_timeline(self):
        def render(**_):
            self.assertFalse(self.timeline.is_playing())

        self.rep.orchestrator.step.side_effect = render
        self.scene.capture(self.frame)

        self.rep.orchestrator.step.assert_called_once_with(
            rt_subframes=4, delta_time=0.0, pause_timeline=True,
        )
        self.assertTrue(self.timeline.is_playing())
        with Image.open(self.frame) as image:
            self.assertEqual((image.size, image.mode), ((3, 2), "RGB"))

    def test_initially_paused_timeline_and_equivalent_quaternion(self):
        self.timeline.pause()

        def render(**_):
            self.orientation[:] *= -1

        self.rep.orchestrator.step.side_effect = render
        self.scene.capture(self.frame)

        self.assertFalse(self.timeline.is_playing())
        self.assertTrue(self.frame.is_file())

    def test_rejects_changes_even_when_step_index_is_unchanged(self):
        changes = [
            (self.position, (0, 2), 0.5, "위치"),
            (self.orientation, (0, slice(None)), [0, 1, 0, 0], "자세"),
            (self.velocity, (0, 2), -1.0, "선속도"),
            (self.velocity, (0, 3), 1.0, "각속도"),
        ]
        for buffer, index, value, name in changes:
            with self.subTest(name=name):
                previous = np.array(buffer[index], copy=True)

                def render(**_):
                    buffer[index] = value

                self.rep.orchestrator.step.side_effect = render
                with self.assertRaisesRegex(RuntimeError, "프레임 촬영 중 물리 상태가 바뀌었습니다"):
                    self.scene.capture(self.frame)
                buffer[index] = previous
                self.assertEqual(self.scene.world.current_time_step_index, 1)
                self.assertTrue(self.timeline.is_playing())
                self.assertFalse(self.frame.exists())

    def test_rejects_physics_step_or_timeline_time_advance(self):
        for obj, attr in ((self.scene.world, "current_time_step_index"), (self.timeline, "time")):
            with self.subTest(attr=attr):
                previous = getattr(obj, attr)

                def render(**_):
                    setattr(obj, attr, previous + 1)

                self.rep.orchestrator.step.side_effect = render
                with self.assertRaisesRegex(RuntimeError, "프레임 촬영 중 물리 상태가 바뀌었습니다"):
                    self.scene.capture(self.frame)
                setattr(obj, attr, previous)
                self.assertTrue(self.timeline.is_playing())
                self.assertFalse(self.frame.exists())

    def test_render_failure_restores_timeline(self):
        self.rep.orchestrator.step.side_effect = ValueError("render failed")

        with self.assertRaisesRegex(ValueError, "render failed"):
            self.scene.capture(self.frame)

        self.assertTrue(self.timeline.is_playing())
        self.assertFalse(self.frame.exists())

    def test_camera_detach_failure_still_destroys_render_product(self):
        self.rgb.detach.side_effect = RuntimeError("detach failed")

        with self.assertRaisesRegex(RuntimeError, "detach failed"):
            self.scene.stop_camera()

        self.product.destroy.assert_called_once()
        self.assertIsNone(self.scene._camera)

    def test_runner_cleans_up_when_camera_setup_changes_pose(self):
        def attach(_):
            self.assertFalse(self.timeline.is_playing())
            self.position[0, 2] = 0.0

        self.rgb.attach.side_effect = attach
        scene = self.scene
        scene._camera = None
        scene.body_path = "/World/Asset"
        scene.materials = scene.surface_combine = {}
        scene.colliders = []
        scene.colliders_without_material = 0
        scene.inertia = None
        scene.mass = 1.0
        scene.com_local = np.zeros(3)
        scene.reset = Mock()
        scene.bbox_diag_m = Mock(return_value=0.1)
        scene.lowest_z = Mock(return_value=0.0)
        scene.place = Mock()
        scene.sample = Mock(return_value={"com": np.zeros(3)})
        scene.energy = Mock(return_value=1.0)
        scene.step = Mock()
        writer = Mock()
        writer.run_dir.return_value = self.output
        spec = Mock()
        spec.max_time_s.return_value = 1.0
        cond = load_conditions(ISAAC_ROOT / "conditions.yaml")
        job = dict(test="drop", condition="base", seed=0, isaac_only=True, ccfg={})
        asset = dict(asset_id="D00048", usd_path="asset.usd")

        with self.assertRaisesRegex(RuntimeError, "카메라 준비 중 물리 상태가 바뀌었습니다"):
            run_job(scene, spec, job, writer, asset, "0" * 64, cond, out_video=True)

        scene.step.assert_not_called()
        writer.write_summary.assert_not_called()
        self.rgb.detach.assert_called_once()
        self.product.destroy.assert_called_once()
        self.assertIsNone(scene._camera)
        self.assertTrue(self.timeline.is_playing())

    def test_runner_preserves_physics_csvs_with_capture_on_and_off(self):
        scene = self.scene
        scene.body_path = "/World/Asset"
        scene.materials = scene.surface_combine = {}
        scene.colliders = []
        scene.colliders_without_material = 0
        scene.inertia = None
        scene.mass = 1.0
        scene.g = -9.81
        scene.dt = 0.002
        scene.com_local = np.zeros(3)
        scene._filter_configured = False
        scene.bbox_diag_m = Mock(return_value=0.1)
        scene.lowest_z = Mock(return_value=0.0)

        def reset():
            scene._contact = dict(filter_configured=False, error=None, steps_with_net_contact_force=0,
                                  steps_with_filtered_contacts=0, force_without_filtered_contacts=0)
            scene._camera = None
            scene.world.current_time_step_index = 0
            self.timeline.time = 0.0
            self.timeline.play()

        def world_step(render):
            self.assertFalse(render)
            self.assertTrue(self.timeline.is_playing())
            scene.world.current_time_step_index += 1
            self.timeline.time += scene.dt
            self.velocity[0, 2] += scene.g * scene.dt
            self.position[0, 2] += self.velocity[0, 2] * scene.dt

        def render(**_):
            self.assertFalse(self.timeline.is_playing())

        def set_world_poses(positions, orientations):
            np.copyto(self.position, positions)
            np.copyto(self.orientation, orientations)

        scene.reset = reset
        scene.world.step = world_step
        scene.obj.set_world_poses = set_world_poses
        scene.obj.set_velocities = lambda velocities: np.copyto(self.velocity, velocities)
        scene.obj.get_net_contact_forces = lambda dt: np.zeros((1, 3))
        self.rep.orchestrator.step.side_effect = render

        conditions_path = ISAAC_ROOT / "conditions.yaml"
        asset = dict(asset_id="D00048", usd_path="asset.usd")
        for test in ("settle", "drop"):               # 빗면은 실시간 촬영을 쓰지 않음
            spec_class = SPECS[test]
            with self.subTest(test=test):
                outputs = {}
                for out_video in (False, True):
                    writer = Writer(conditions_path, date="20261223", root=self.output / str(out_video))
                    cond = writer.cond
                    cond["video"].update(width=3, height=2)
                    spec = spec_class(cond["tests"][test], cond["common"])
                    spec.max_time_s = Mock(return_value=0.04)
                    job = dict(test=test, condition="base", seed=0, isaac_only=True, ccfg={})
                    status, out = run_job(scene, spec, job, writer, asset, "0" * 64, cond, out_video)
                    self.assertEqual(status, "unsettled")
                    self.assertEqual(scene.world.current_time_step_index, 20)
                    meta = json.loads((out / "meta.json").read_text(encoding="utf-8"))
                    self.assertEqual(meta["video_frames"], 3 if out_video else 0)
                    self.assertEqual(len(list((out / "frames_visual").glob("*.png"))), meta["video_frames"])
                    outputs[out_video] = out
                for filename in ("timeseries.csv", f"timeseries_{test}.csv", "summary.csv"):
                    self.assertEqual((outputs[True] / filename).read_bytes(), (outputs[False] / filename).read_bytes())


if __name__ == "__main__":
    unittest.main()
