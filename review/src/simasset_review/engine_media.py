"""Prepare local playback media for the archived D00048 engine comparison."""

import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import unicodedata

from .engine_import_source import Archive, BATCHES, MJ_ROOT, build, close, raw_samples, require, tilt


PHOTO_BATCH = Path("verified/photos/data-u7EHk03U")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
FRAME_NAME = re.compile(r"\d{2}_(\d{4})\.png")


def save_file(destination, data):
    if destination.exists() and destination.read_bytes() == data:
        return
    with tempfile.NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            handle.write(data)
            handle.close()
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)


def publish(media, name, data):
    save_file(media / name, data)
    return f"media/{name}"


def read_manifest(archive, name):
    path = Path(name)
    if not (archive.root / path).is_file():
        return {}
    entries = {}
    for line in archive.read(path).decode("ascii").splitlines():
        digest, relative = line.split(maxsplit=1)
        require(re.fullmatch(r"[a-f0-9]{64}", digest) and relative not in entries,
                path, "invalid frame manifest entry")
        entries[relative] = digest
    return entries


def publish_png(archive, media, name, source, dimensions, checksum=None):
    image = archive.read(source)
    require(len(image) >= 33 and image[:8] == PNG_SIGNATURE and image[12:16] == b"IHDR"
            and struct.unpack_from(">II", image, 16) == dimensions,
            source, "PNG dimensions or header mismatch")
    if checksum is not None:
        require(archive.files[source.as_posix()]["sha256"] == checksum, source, "frame hash mismatch")
    return publish(media, name, image)


def photo_focus(row):
    """Project D00048's COM into the 16:9 wide camera used by the photo pass.

    Use this only for the paused 2 s detail. Preserve the full frame when the
    source camera differs or the projected centre would be outside the image.
    """
    eye = (320, -1320, 390)  # mm
    target = (-10, -100, 85)
    forward = [b - a for a, b in zip(eye, target)]
    right = [forward[1], -forward[0], 0]
    forward = [v / math.hypot(*forward) for v in forward]
    right = [v / math.hypot(*right) for v in right]
    up = [right[1] * forward[2], -right[0] * forward[2],
          right[0] * forward[1] - right[1] * forward[0]]
    offset = [row[axis] - origin for axis, origin in zip("xyz", eye)]

    def dot(axis):
        return sum(a * b for a, b in zip(offset, axis))

    depth = dot(forward)
    if depth <= 0:
        return None
    scale = 25 / (20.955 * depth)  # focal length / horizontal aperture
    x, y = 0.5 + dot(right) * scale, 0.5 - dot(up) * scale * 16 / 9
    if not (0 < x < 1 and 0 < y < 1):
        return None
    return [round(x, 6), round(y, 6)]


def isaac_frames(archive, media, name, raw, directory, batch, manifest):
    frames = []
    for path in sorted((archive.root / directory).glob("*.png")):
        match = FRAME_NAME.fullmatch(path.name)
        if not match:
            continue
        stamp_ms = int(match[1])
        index, remainder = divmod(stamp_ms, 2)
        require(remainder == 0 and index < len(raw) and close(raw[index]["t"], stamp_ms / 1000),
                path.name, "frame has no corresponding physics sample")
        source = directory / path.name
        key = source.relative_to(batch).as_posix()
        require(key in manifest, source, "frame absent from archive manifest")
        src = publish_png(archive, media, f"{name}-{stamp_ms:04d}.png",
                          source, (2560, 1440), manifest[key])
        frame = {"t": stamp_ms / 1000, "src": src}
        if stamp_ms == 2000 and batch == PHOTO_BATCH:
            frame["focus"] = photo_focus(raw[index])
        frames.append(frame)
    frames.sort(key=lambda frame: frame["t"])
    require(len({frame["t"] for frame in frames}) == len(frames), name, "duplicate frame timestamp")
    return frames


def probe_video(path, simulation_end):
    payload = subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries",
        "stream=codec_name,codec_tag_string,pix_fmt,width,height,avg_frame_rate,duration"
        ":frame=best_effort_timestamp_time",
        "-of", "json", os.fspath(path),
    ], timeout=60)
    info = json.loads(payload)
    stream = info["streams"][0]
    pts = [float(frame["best_effort_timestamp_time"]) for frame in info["frames"]]
    fps = float(Fraction(stream["avg_frame_rate"]))
    require(stream["codec_name"] == "h264" and stream["codec_tag_string"] == "avc1"
            and stream["pix_fmt"] == "yuv420p", path.name, "unexpected playback codec")
    require(pts and fps > 0 and close(pts[0], 0)
            and all(close(point, index / fps, 1e-6) for index, point in enumerate(pts))
            and abs(simulation_end - pts[-1]) <= 1 / fps,
            path.name, "video timestamps do not match the source timeline")
    return {
        "first_pts_s": pts[0],
        "last_pts_s": pts[-1],
        "duration_s": float(stream["duration"]),
        "fps": fps,
        "codec": stream["codec_name"],
        "width": stream["width"],
        "height": stream["height"],
        "mapping": "presentation_timestamp_seconds",
    }, pts


def mj_reference_frames(archive, media, name, timing, pts):
    reference_dir = Path("reference")
    if not (archive.root / reference_dir / "frames.json").is_file():
        return []
    frames = []
    for item in archive.json(reference_dir / "frames.json"):
        filename = item["file"]
        if not re.fullmatch(r"visual_\d{2}_\d{4}\.png", filename):
            continue
        source = reference_dir / filename
        if not (archive.root / source).is_file():
            continue
        index, target = item["frame"], item["ms"] / 1000
        require(0 <= index < len(pts) and close(item["pts"], pts[index])
                and abs(target - pts[index]) <= 0.5 / timing["fps"] + 1e-6,
                source, "frame does not correspond to original MP4 timestamp")
        src = publish_png(archive, media, f"{name}-{item['ms']:04d}.png", source,
                          (timing["width"], timing["height"]))
        frames.append({"t": pts[index], "target_t": target, "src": src})
    return sorted(frames, key=lambda frame: frame["t"])


def prepare(source, public):
    archive = Archive(source.resolve())
    media = (public / "media").resolve()
    require(not media.is_relative_to(archive.root), media, "output cannot be inside source archive")
    require(all(unicodedata.is_normalized("NFC", part) for part in media.parts),
            media, "output path must use Unicode NFC")
    runs = build(archive)["runs"]
    order_manifest = read_manifest(archive, "order-images.sha256")
    photo_manifest = read_manifest(archive, "photos-images.sha256")
    counts = {"runs": 0, "csv": 0, "videos": 0, "frames": 0}
    media.mkdir(parents=True, exist_ok=True)

    for run in runs:
        group, seed, repeat = run["group"], run["seed"], run["repeat"]
        name = f"{group}-{seed}-{repeat}"
        run_dir = (MJ_ROOT / f"file_base_seed{seed}" if group == "mj"
                   else BATCHES[repeat] / group / f"seed{seed}")
        sample_path = run_dir / ("timeseries.csv" if group == "mj" else "isaac.csv")
        raw = raw_samples(archive, sample_path)
        csv_data = archive.read(sample_path)
        points = [[round(row["t"], 3), tilt(row), row["z"]] for row in raw]
        frames, frame_source, video, timing = [], None, None, None

        if group == "mj":
            clip = run_dir / "clip_visual.mp4"
            if clip.as_posix() in archive.files:
                timing, pts = probe_video(archive.root / clip, points[-1][0])
                video = publish(media, f"{name}.mp4", archive.read(clip))
                frames = mj_reference_frames(archive, media, name, timing, pts)
                frame_source = "video_reference_frames"
        elif repeat == 2:
            frames = isaac_frames(archive, media, name, raw, run_dir, BATCHES[2], order_manifest)
            frame_source = "same_run"
        else:
            photo_dir = PHOTO_BATCH / group / f"seed{seed}"
            photo_csv = photo_dir / "isaac.csv"
            if (archive.root / photo_csv).is_file() and archive.read(photo_csv) == csv_data:
                frames = isaac_frames(archive, media, name, raw, photo_dir, PHOTO_BATCH, photo_manifest)
                frame_source = "photo_pass_exact_trajectory"

        csv_url = publish(media, f"{name}.csv", csv_data)
        document = {
            "group": group, "seed": seed, "repeat": repeat,
            "points": points, "duration_s": points[-1][0],
            "frames": frames, "frame_source": frame_source if frames else None,
            "video": video, "video_timing": timing, "csv": csv_url,
            "csv_sha256": archive.files[sample_path.as_posix()]["sha256"],
        }
        publish(media, f"{name}.json",
                json.dumps(document, separators=(",", ":"), allow_nan=False).encode("utf-8"))
        counts["runs"] += 1
        counts["csv"] += 1
        counts["videos"] += int(video is not None)
        counts["frames"] += len(frames)

    require(all(unicodedata.is_normalized("NFC", path.name) for path in media.iterdir()),
            media, "saved filename did not round-trip as Unicode NFC")
    return counts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="D00048 sensitivity archive")
    parser.add_argument("--public", type=Path, required=True, help="viewer document root")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(prepare(args.source, args.public)))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
