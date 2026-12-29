import csv
import contextlib
import io
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

import engines
import test_extra


class Media(unittest.TestCase):
    def test_hash_checked_before_engine(self):
        with TemporaryDirectory() as tmp:
            src = test_extra.SAMPLES
            with (src / "assets_extra.csv").open(encoding="utf-8-sig") as f:
                row = next(csv.DictReader(f))
            row["usd_sha256"] = "0" * 64
            path = Path(tmp) / "list.csv"
            with path.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=list(row))
                writer.writeheader()
                writer.writerow(row)
            with self.assertRaisesRegex(SystemExit, "해시"):
                test_extra.run_extra.main(["--assets-root", str(src), "--assets-csv", str(path), "--inspect"])

    def test_partial_capture_keeps_physics_and_continues(self):
        calls = []
        test_extra.fake_isaac(calls)
        def capture(self, replay, dest, *args):
            if 'base_seed0' in str(dest):
                raise RuntimeError("no RGB")
            return 0
        try:
            with patch.object(engines.IsaacSim, "render", capture), contextlib.redirect_stderr(io.StringIO()):
                code, docs, out, _ = test_extra.run("partial", "--assets", "cloth", "--tests", "drop", engine="isaac")
        finally:
            import sys
            for key in list(sys.modules):
                if key.split(".")[0] == "isaacsim":
                    del sys.modules[key]
        self.assertEqual(code, 1)
        self.assertEqual(len(docs), 2)
        for doc in docs.values():
            self.assertEqual(doc["status"], "ok")
            self.assertEqual(doc["video_status"], "render_failed")
            self.assertIn("max_stretch_pct", doc["metrics"])
        self.assertEqual(len(list(out.rglob("nodes.npz"))), 2)
        self.assertEqual(len(list(out.rglob("video_error.txt"))), 2)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_encode_extra(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for key, fps, count, status in [
                ("valid", 60, 1, "frames_ready"), ("wrong_rate", 30, 1, "frames_ready"),
                ("partial", 60, 2, "frames_ready"), ("failed", 60, 1, "render_failed")]:
                run = root / key
                frames = run / "frames_visual"
                frames.mkdir(parents=True)
                Image.new("RGB", (16, 16)).save(frames / "00000.png")
                (run / "result.json").write_text(json.dumps(dict(video_frames=count, video_fps=fps, video_status=status)))
            script = Path(__file__).resolve().parents[1] / "isaac_env/encode_videos.sh"
            proc = subprocess.run(["bash", script, root], env=dict(os.environ, FPS="60"), capture_output=True)
            self.assertEqual(proc.returncode, 1)
            self.assertEqual(list(root.rglob("*.mp4")), [root / "valid/clip_visual.mp4"])
