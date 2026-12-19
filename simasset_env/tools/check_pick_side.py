"""Compare a control pick run and a side recording locally. Requires ffprobe."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def timestamps(path):
    return subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "frame=best_effort_timestamp_time", "-of", "csv=p=0", str(path),
    ]).split()


def check(control, standard, side):
    names = ("timeseries.csv", "timeseries_pick.csv", "clip_visual.mp4")
    clips = {p.relative_to(standard) for p in standard.rglob("clip_visual.mp4")}
    expected = {p.relative_to(control) for p in control.rglob("clip_visual.mp4")}
    manifests = {p.relative_to(side).with_name("clip_visual.mp4") for p in side.rglob("manifest.json")}
    if not clips or clips != expected or clips != manifests:
        raise ValueError("세 폴더의 영상 실행 목록을 확인하세요.")
    for clip in sorted(clips):
        run = clip.parent
        manifest = json.loads((side / run / "manifest.json").read_text(encoding="utf-8"))
        meta = json.loads((standard / run / "meta.json").read_text(encoding="utf-8"))
        for key in ("run_id", "common_hash", "common_version", "scene_xml_sha256", "mujoco", "seed"):
            if meta[key] != manifest[key]:
                raise ValueError(f"{run}: {key}")
        for name in (*names, "clip_collision.mp4", "summary.csv"):
            if digest(control / run / name) != digest(standard / run / name):
                raise ValueError(f"{run}: 표준 결과 변경 {name}")
        for name in (*names, "clip_side.mp4"):
            source = side if name == "clip_side.mp4" else standard
            if digest(source / run / name) != manifest["files"][name]["sha256"]:
                raise ValueError(f"{run}: 해시 불일치 {name}")
        times = timestamps(standard / clip)
        if not times or times != timestamps(side / run / "clip_side.mp4"):
            raise ValueError(f"{run}: 영상 시점 불일치")
        print(f"{run} · {len(times)} frames · OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for folder in ("control", "standard", "side"):
        parser.add_argument(folder, type=Path)
    args = parser.parse_args()
    check(args.control, args.standard, args.side)
