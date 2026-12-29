"""실제 USD와 모의 Isaac 카메라로 재생 경로를 확인합니다."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image
from pxr import Gf, Usd, UsdGeom

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "isaac_env")]

from common import isaac_scene
from engines import IsaacSim


class ReplayCompat(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.frames = Path(tmp.name) / "frames_visual"
        self.stage = Usd.Stage.CreateInMemory()
        self.stage.SetEndTimeCode(1)
        self.op = UsdGeom.Xform.Define(self.stage, "/Body").AddTransformOp()
        self.nodes = UsdGeom.Mesh.Define(self.stage, "/Soft").CreatePointsAttr()
        for f in (0, 1):
            self.op.Set(Gf.Matrix4d().SetTranslate((f, 0, 0)), f)
            self.nodes.Set([(0, 0, f)], f)

        omni = ModuleType("omni")
        omni.timeline = Mock()
        omni.replicator = ModuleType("omni.replicator")
        rep = omni.replicator.core = ModuleType("omni.replicator.core")
        rep.orchestrator, rep.create, rep.annotators = Mock(), Mock(), Mock()
        self.rgb = rep.annotators.get.return_value
        self.product = rep.create.render_product.return_value
        isaac = ModuleType("isaacsim")
        isaac.SimulationApp = Mock()
        isaac.core = ModuleType("isaacsim.core")
        isaac.core.simulation_manager = Mock()
        isaac.core.experimental = ModuleType("isaacsim.core.experimental")
        isaac.core.experimental.utils = ModuleType("isaacsim.core.experimental.utils")
        isaac.core.experimental.utils.stage = Mock()
        self.enterContext(patch.dict(sys.modules, {
            "omni": omni, "omni.timeline": omni.timeline, "omni.replicator": omni.replicator,
            "omni.replicator.core": rep, "isaacsim": isaac, "isaacsim.core": isaac.core,
            "isaacsim.core.simulation_manager": isaac.core.simulation_manager,
            "isaacsim.core.experimental": isaac.core.experimental,
            "isaacsim.core.experimental.utils": isaac.core.experimental.utils,
            "isaacsim.core.experimental.utils.stage": isaac.core.experimental.utils.stage,
        }))
        self.enterContext(patch.object(isaac_scene, "_APP", None))
        self.engine = IsaacSim(3, 2)
        self.engine.stage_utils.open_stage.return_value = True, self.stage
        self.frame = np.ones((2, 3, 4), dtype=np.uint8)

    def render(self):
        return self.engine.render("replay.usdc", self.frames, np.zeros(3), 0.1)

    @patch("common.isaac_scene.time.sleep")
    def test_uses_one_app_and_retries_same_pose(self, sleep):
        seen = []

        def read():
            seen.append((self.op.Get()[3][0], self.nodes.Get()[0][2]))
            return None if len(seen) == 1 else self.frame

        self.rgb.get_data.side_effect = read
        self.assertEqual(self.render(), 2)
        self.assertEqual(seen, [(0, 0), (0, 0), (1, 1)])
        self.assertEqual(self.engine.app.update.call_count, 3 + 12 + 1)
        self.engine.sim.step.assert_not_called()
        self.product.destroy.assert_called_once()
        for f in (0, 1):
            with Image.open(self.frames / f"{f:05d}.png") as im:
                self.assertEqual((im.size, im.mode), ((3, 2), "RGB"))

    def test_rejects_motion_during_capture(self):
        def read():
            self.nodes.Set([(0, 0, 8)])
            return self.frame

        self.rgb.get_data.side_effect = read
        with self.assertRaisesRegex(RuntimeError, "재생값 불일치"):
            self.render()
        self.assertFalse(list(self.frames.glob("*.png")))
        self.product.destroy.assert_called_once()

    @patch("common.isaac_scene.time.monotonic", side_effect=[0, 180])
    def test_first_timeout(self, clock):
        self.rgb.get_data.return_value = None
        with self.assertRaisesRegex(RuntimeError, "180초"):
            self.render()
        self.product.destroy.assert_called_once()

    @patch("common.isaac_scene.time.monotonic", side_effect=[0, 1, 6])
    def test_later_timeout(self, clock):
        self.rgb.get_data.side_effect = [self.frame, None]
        with self.assertRaisesRegex(RuntimeError, "5초"):
            self.render()
        self.assertEqual(list(self.frames.glob("*.png")), [self.frames / "00000.png"])
        self.product.destroy.assert_called_once()


if __name__ == "__main__":
    unittest.main()
