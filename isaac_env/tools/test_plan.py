"""실행 목록과 시작 자세 확인의 회귀 검사 (Isaac 불필요). 잘못된 입력을 GPU 를 켜기 전에 막는지 봅니다."""
import contextlib
import io
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common.mujoco_ref import read_start
from result_writer import load_conditions
from runner import main

COND = load_conditions(ROOT / "conditions.yaml")
GOOD = "0,1,2,3,1,0,0,0"


class PlanTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "a.usda").write_text("#usda 1.0\n", encoding="utf-8")
        (self.root / "assets.csv").write_text(
            "asset_id,usd_path,usd_sha256,body_prim,mujoco_asset_id,mujoco_material,isaac_only,source,note\n"
            "a,a.usda,,,a,file,0,t,\nsolo,a.usda,,,,,1,t,\n", encoding="utf-8")
        for seed in (0, 1):
            self.record(GOOD, seed)

    def record(self, row, seed=0):
        for condition in COND["tests"]["settle"]["conditions"]:
            d = self.root / "settle" / "a" / f"file_{condition}_seed{seed}"
            d.mkdir(parents=True, exist_ok=True)
            (d / "timeseries.csv").write_text("t,x,y,z,qw,qx,qy,qz\n" + (row + "\n" if row else ""), encoding="utf-8")
        return d / "timeseries.csv"

    def plan(self, *extra, asset="a", tests="settle"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--asset", asset, "--tests", tests, "--assets-csv", str(self.root / "assets.csv"),
                         "--assets-root", str(self.root), "--mujoco-root", str(self.root),
                         "--out-root", str(self.root / "out"), "--date", "20261230", "--dry-run", *extra])
        self.assertEqual(code, 0)
        return [line for line in out.getvalue().splitlines() if line.startswith("JOB")]

    def test_valid_plan_passes_without_creating_results(self):
        self.assertEqual(len(self.plan("--seeds", "0-1")), 2 * len(COND["tests"]["settle"]["conditions"]))
        self.assertFalse((self.root / "out").exists())

    def test_bad_start_values_name_the_file(self):
        cases = {"0,1,2,3,0,0,0,0": "0에 가깝", "0,1,2,3,1e-5,0,0,0": "0에 가깝",
                 "0,1,2,3,1e200,0,0,0": "너무 커서", "nan,1,2,3,1,0,0,0": "유한하지 않은",
                 "0,1,inf,3,1,0,0,0": "유한하지 않은", "0,1,2,3,1,nan,0,0": "유한하지 않은",
                 "0,1,2,3,1,,0,0": "숫자로 읽지 못", "": "숫자로 읽지 못"}
        for row, message in cases.items():
            with self.subTest(row=row):
                path = self.record(row)
                with self.assertRaisesRegex(SystemExit, message) as error:
                    self.plan("--seeds", "0")
                self.assertIn(str(path.parent.parent), str(error.exception))

    def test_rounded_quaternion_is_normalized(self):
        self.record("0,1,2,3,0.707,0.707,0,0")
        start = read_start(self.root, "settle", "a", "file", next(iter(COND["tests"]["settle"]["conditions"])), 0)
        self.assertAlmostEqual(float(np.linalg.norm(start.quat)), 1.0, places=12)
        np.testing.assert_allclose(start.com_m, [0.001, 0.002, 0.003])

    def test_duplicate_runs_stop(self):
        for asset in ("a", "solo"):
            for extra, tests in ((["--seeds", "0,0"], "settle"), (["--seeds", "0-1,1"], "settle"),
                                 (["--seeds", "0"], "settle,settle")):
                with self.subTest(asset=asset, extra=extra, tests=tests):
                    with self.assertRaisesRegex(SystemExit, "두 번 이상.*seed"):
                        self.plan(*extra, asset=asset, tests=tests)

    def test_empty_plan_stops(self):
        with self.assertRaisesRegex(SystemExit, "앞 숫자가 뒤 숫자보다"):
            self.plan("--seeds", "3-1")
        with self.assertRaisesRegex(SystemExit, "비어 있습니다"):
            self.plan("--seeds", "0", tests=",")
        with self.assertRaisesRegex(SystemExit, "기록이 빠진"):
            self.plan("--seeds", "7")


if __name__ == "__main__":
    unittest.main()
