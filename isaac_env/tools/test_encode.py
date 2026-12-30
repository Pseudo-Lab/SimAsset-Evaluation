import json
import shutil
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("bash"), "ffmpeg and bash required")
class EncodeTest(unittest.TestCase):
    def test_mixed_batch(self):
        script = Path(__file__).resolve().parents[1] / "encode_videos.sh"
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("empty", "partial", "complete", "live", "existing", "extra", "failed", "wrong_rate"):
                run = root / name
                frames = run / "frames_visual"
                frames.mkdir(parents=True)
                if name == "empty":
                    continue
                if name == "existing":
                    (run / "clip_visual.mp4").write_bytes(b"keep")
                    continue
                if name in ("extra", "failed", "wrong_rate"):
                    (run / "result.json").write_text(json.dumps(dict(
                        video_frames=1, video_fps=30 if name == "wrong_rate" else 60,
                        video_status="render_failed" if name == "failed" else "frames_ready")))
                elif name == "live":
                    (run / "meta.json").write_text(json.dumps(dict(video_frames=1)))
                else:
                    count = 2 if name == "partial" else 1
                    (run / "replay.json").write_text(json.dumps(dict(video_frames=count, frames=[{}]*count, fps=60)))
                Image.new("RGB", (16, 16)).save(frames / "00000.png")
            result = subprocess.run(["bash", script, root], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            for name in ("empty", "partial", "failed", "wrong_rate"):
                self.assertFalse((root / name / "clip_visual.mp4").exists())
            for name in ("complete", "live", "extra"):
                self.assertGreater((root / name / "clip_visual.mp4").stat().st_size, 0, result.stderr)
            self.assertEqual((root / "existing/clip_visual.mp4").read_bytes(), b"keep")
