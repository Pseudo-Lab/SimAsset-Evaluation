"""Check discovery and replay with real USD prim types, without starting Kit."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.isaac_scene import Scene
from replay import static_body

try:
    from pxr import Usd, UsdGeom, UsdPhysics
except ImportError:
    Usd = None


@unittest.skipIf(Usd is None, "requires usd-core")
class InstanceCollisionTest(unittest.TestCase):
    def load(self, instance, collision=True):
        stage = Usd.Stage.CreateInMemory()
        UsdGeom.Xform.Define(stage, "/Source")
        shape = UsdGeom.Cube.Define(stage, "/Source/Shape").GetPrim()
        if collision:
            UsdPhysics.CollisionAPI.Apply(shape)
        body = UsdGeom.Xform.Define(stage, "/World/Asset/Body").GetPrim()
        body.GetReferences().AddInternalReference("/Source")
        body.SetInstanceable(instance)
        UsdPhysics.RigidBodyAPI.Apply(body)
        scene = Scene.__new__(Scene)
        scene.stage = stage
        scene._read_materials = Mock(return_value={})
        with patch.dict(sys.modules, {"isaacsim.core.utils.stage": Mock()}):
            scene.load_asset("fixture.usd")
        return scene

    def test_replay(self):
        for instance in (False, True):
            with self.subTest(instance=instance):
                scene = self.load(instance)
                collider, = scene.colliders
                self.assertEqual(str(collider.GetPath()), "/World/Asset/Body/Shape")
                self.assertEqual(collider.IsInstanceProxy(), instance)
                place, verify = static_body(scene)
                pose = np.array([0., 1., 2., 3., 1., 0., 0., 0.])
                place(pose)
                verify(pose)
                self.assertEqual(UsdPhysics.CollisionAPI(collider).GetCollisionEnabledAttr().Get(), instance)
                source = scene.stage.GetPrimAtPath("/Source/Shape")
                self.assertTrue(UsdPhysics.CollisionAPI(source).GetCollisionEnabledAttr().Get())

    def test_missing_collider_still_fails(self):
        with self.assertRaisesRegex(RuntimeError, "CollisionAPI"):
            self.load(True, collision=False)
