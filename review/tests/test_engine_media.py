import hashlib
import json
from pathlib import Path
import struct
import zlib

import pytest

from simasset_review import engine_media


TRACE = b"step,t,x,y,z,qw,qx,qy,qz,contact_N\n0,0,0,0,100,1,0,0,0,0\n1,0.002,0,0,99,0,1,0,0,0\n"


def write_source(archive, relative, data):
    file = archive / relative
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(data)


def png():
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    width, height = 2560, 1440
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    image = zlib.compress(bytes((width * 3 + 1) * height))
    return engine_media.PNG_SIGNATURE + chunk(b"IHDR", header) + chunk(b"IDAT", image) + chunk(b"IEND", b"")


def test_prepare_uses_matching_photo_trajectory_and_keeps_original_trace(tmp_path, monkeypatch):
    source = tmp_path / "source"
    public = tmp_path / "public"
    cases = [("native", 0, 1), ("native", 1, 1), ("native", 0, 2), ("mj", 1, 1)]
    monkeypatch.setattr(engine_media, "build", lambda archive: {
        "runs": [{"group": group, "seed": seed, "repeat": repeat} for group, seed, repeat in cases]
    })
    image = png()
    digest = hashlib.sha256(image).hexdigest()
    photo_manifest = []
    for seed in (0, 1):
        run = Path(f"native/seed{seed}")
        write_source(source, engine_media.BATCHES[1] / run / "isaac.csv", TRACE)
        photo_trace = TRACE if seed == 0 else TRACE.replace(b",99,", b",98,")
        write_source(source, engine_media.PHOTO_BATCH / run / "isaac.csv", photo_trace)
        write_source(source, engine_media.PHOTO_BATCH / run / "01_0002.png", image)
        photo_manifest.append(f"{digest}  {run}/01_0002.png\n")
    write_source(source, "photos-images.sha256", "".join(photo_manifest).encode())
    order = Path("native/seed0")
    write_source(source, engine_media.BATCHES[2] / order / "isaac.csv", TRACE)
    write_source(source, engine_media.BATCHES[2] / order / "01_0002.png", image)
    write_source(source, "order-images.sha256", f"{digest}  {order}/01_0002.png\n".encode())
    write_source(source, engine_media.MJ_ROOT / "file_base_seed1/timeseries.csv", TRACE)

    assert engine_media.prepare(source, public) == {"runs": 4, "csv": 4, "videos": 0, "frames": 2}

    def read(run):
        return json.loads((public / "media" / f"{run}.json").read_text())

    matched = read("native-0-1")
    assert matched["points"] == [[0, 0, 100], [0.002, 180, 99]]
    assert matched["duration_s"] == 0.002
    assert matched["frame_source"] == "photo_pass_exact_trajectory"
    assert matched["frames"] == [{"t": 0.002, "src": "media/native-0-1-0002.png"}]
    assert (public / matched["frames"][0]["src"]).read_bytes() == image
    assert (public / matched["csv"]).read_bytes() == TRACE
    assert read("native-1-1")["frames"] == []
    assert read("native-1-1")["frame_source"] is None
    assert read("native-0-2")["frame_source"] == "same_run"
    assert read("mj-1-1")["video"] is None
    assert read("mj-1-1")["video_timing"] is None
    assert engine_media.prepare(source, public) == {"runs": 4, "csv": 4, "videos": 0, "frames": 2}


def test_frames_reject_timestamp_without_a_physics_sample(tmp_path):
    source = tmp_path / "source"
    directory = Path("native/seed0")
    write_source(source, directory / "01_0001.png", png())
    with pytest.raises(ValueError, match="no corresponding physics sample"):
        engine_media.isaac_frames(engine_media.Archive(source), tmp_path, "native-0-1",
                                  [{"t": 0}, {"t": 0.002}], directory, Path("."), {})


def test_video_uses_presentation_timestamps_instead_of_container_length(tmp_path, monkeypatch):
    probe = {
        "streams": [{
            "codec_name": "h264", "codec_tag_string": "avc1", "pix_fmt": "yuv420p",
            "width": 640, "height": 480, "avg_frame_rate": "60/1", "duration": "0.050000",
        }],
        "frames": [{"best_effort_timestamp_time": f"{index / 60:.6f}"} for index in range(3)],
    }
    monkeypatch.setattr(engine_media.subprocess, "check_output", lambda *args, **kw: json.dumps(probe))
    timing, points = engine_media.probe_video(tmp_path / "source.mp4", 0.034)
    assert points == [0, 0.016667, 0.033333]
    assert timing["last_pts_s"] == 0.033333
    assert timing["duration_s"] == 0.05
    with pytest.raises(ValueError, match="timestamps do not match"):
        engine_media.probe_video(tmp_path / "source.mp4", 0.1)


def test_photo_focus_uses_only_the_wide_camera_and_visible_points():
    focus = engine_media.photo_focus
    assert focus(dict(x=-10, y=-100, z=85)) == [0.5, 0.5]
    assert focus(dict(x=320, y=-1320, z=390)) is None
    assert focus(dict(x=10000, y=0, z=0)) is None
    x, y = focus(dict(x=96.292, y=69.743, z=35.002))
    assert 0.61 < x < 0.64
    assert 0.50 < y < 0.54
