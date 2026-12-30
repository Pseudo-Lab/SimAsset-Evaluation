"""시작 높이 맞추기 점검 (Isaac·GPU 불필요). python3 isaac_env/tools/test_start_height.py"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from common.geometry import origin_from_com, qnorm, rotate  # noqa: E402
from result_writer import load_conditions  # noqa: E402
from runner import match_start_height  # noqa: E402
from tests_isaac.incline import slope_axes  # noqa: E402

TESTS = load_conditions(HERE / "conditions.yaml")["tests"]
BOX = np.array([[x, y, z] for x in (-.05, .05) for y in (-.03, .03) for z in (0, .2)])
Q = qnorm(np.array([np.cos(0.3), 0.0, np.sin(0.3), 0.02]))


class StartHeightTest(unittest.TestCase):
    def start(self, test, com_mujoco, com_usd, points=BOX):
        """MuJoCo 가 놓은 상자를 USD 질량 중심으로 옮겨 놓았을 때."""
        n = slope_axes(np.radians(45.0))[1] if test == "incline" else np.array([0, 0, 1.0])
        self.h = {"settle": 0.001, "drop": 1.0, "incline": 0.002}[test]
        R = np.column_stack([rotate(Q, e) for e in np.eye(3)])
        self.gap = lambda o: float(((BOX @ R.T + o) @ n).min())
        mujoco = np.array([0.01, 0.02, 0.0])
        mujoco = mujoco + (self.h - self.gap(mujoco)) * n
        com = mujoco + rotate(Q, com_mujoco)
        scene = SimpleNamespace(exact_collider_points_body=lambda: points)
        origin = origin_from_com(com, Q, com_usd)
        return origin, *match_start_height(scene, test, TESTS[test], origin, Q)

    def test_same_mass_center_is_untouched(self):
        for test in ("settle", "drop", "incline"):
            before, after, moved, info = self.start(test, [0, 0, .1], [0, 0, .1])
            np.testing.assert_array_equal(before, after)
            self.assertFalse(moved.any())
            self.assertAlmostEqual(info["com_matched_gap_mm"], self.h * 1000, places=6)

    def test_different_mass_center_would_start_inside_the_floor(self):
        for test in ("settle", "drop", "incline"):
            before, after, moved, _ = self.start(test, [0, 0, .1], [0, 0, .12])
            self.assertLess(self.gap(before), self.h - 0.01)            # 고치기 전: 1 cm 넘게 낮음
            self.assertAlmostEqual(self.gap(after), self.h, places=9)
            np.testing.assert_allclose(after - before, moved)

    def test_non_mesh_collider_is_left_alone(self):
        before, after, moved, info = self.start("settle", [0, 0, .1], [0, 0, .12], points=None)
        np.testing.assert_array_equal(before, after)
        self.assertFalse(info["checked"])


if __name__ == "__main__":
    unittest.main()
