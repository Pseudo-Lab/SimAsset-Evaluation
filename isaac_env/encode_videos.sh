#!/usr/bin/env bash
# 영상 프레임(frames_visual/*.png)을 mp4 로 묶습니다. GPU 필요 없음 (인스턴스나 노트북에서)
#   사용: bash isaac_env/encode_videos.sh results/isaac_sim-6.2.0-native-r1-20261222
# 결과: 같은 실행 폴더의 clip_visual.mp4 (H.264, yuv420p, 60 fps, 공통규약 8장 형식). PNG 원본을 보존합니다
set -euo pipefail
[[ $# -eq 1 && -d "$1" ]] || { echo '사용: encode_videos.sh <묶음 폴더>' >&2; exit 2; }
command -v ffmpeg >/dev/null || { echo 'ffmpeg 가 없습니다: sudo apt-get install -y ffmpeg' >&2; exit 2; }
FPS=${FPS:-60}
n=0
failed=0
while IFS= read -r -d '' d; do
  run=$(dirname "$d")
  if [[ -e "$run/clip_visual.mp4" ]]; then
    echo "기존 영상 보존: $run" >&2
    continue
  fi
  if ! python3 - "$d" "$FPS" <<'PYFRAME'
import json
import sys
from pathlib import Path

frames = Path(sys.argv[1])
report = frames.parent / "replay.json"
if not report.is_file():
    report = frames.parent / "meta.json"
if not report.is_file():
    report = frames.parent / "result.json"
if not report.is_file():
    sys.exit("완료 기록 없음")
info = json.loads(report.read_text(encoding="utf-8"))
count = info["video_frames"]
if report.name == "result.json" and (info.get("video_status") != "frames_ready" or info.get("video_fps") != float(sys.argv[2])):
    sys.exit("추가 검사 촬영 미완료 또는 FPS 불일치")
if report.name == "replay.json" and (len(info["frames"]) != count or info["fps"] != float(sys.argv[2])):
    sys.exit("재생 기록의 프레임 수 또는 FPS 불일치")
if count <= 0 or sorted(p.name for p in frames.glob("*.png")) != [f"{i:05d}.png" for i in range(count)]:
    sys.exit("프레임 누락 또는 개수 불일치")
PYFRAME
  then
    echo "인코딩 보류: $run" >&2
    failed=$((failed+1))
    continue
  fi
  tmp=$(mktemp -d "$run/.encode-XXXXXX")
  if ffmpeg -nostdin -loglevel error -xerror -n -framerate "$FPS" -i "$d/%05d.png" -c:v libx264 -preset veryfast \
      -pix_fmt yuv420p -vf "pad=ceil(iw/2)*2:ceil(ih/2)*2" "$tmp/clip.mp4" &&
      [[ -s "$tmp/clip.mp4" ]] && ln "$tmp/clip.mp4" "$run/clip_visual.mp4"; then
    n=$((n+1))
  else
    echo "인코딩 실패: $run" >&2
    failed=$((failed+1))
  fi
  rm -f "$tmp/clip.mp4"
  rmdir "$tmp"
done < <(find "$1" -type d -name frames_visual -print0)
echo "영상 ${n}개 생성, ${failed}개 확인 필요"
[[ $failed -eq 0 ]] || exit 1
