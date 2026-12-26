#!/usr/bin/env bash
# 영상 프레임(frames_visual/*.png)을 mp4 로 묶습니다. GPU 필요 없음 (인스턴스나 노트북에서)
#   사용: bash isaac_env/encode_videos.sh results/isaac_sim-6.2.0-native-r1-20261222
# 결과: 같은 실행 폴더의 clip_visual.mp4 (H.264, yuv420p, 60 fps, 공통규약 8장 형식). PNG 원본을 보존합니다
set -euo pipefail
[[ $# -eq 1 && -d "$1" ]] || { echo '사용: encode_videos.sh <묶음 폴더>' >&2; exit 2; }
command -v ffmpeg >/dev/null || { echo 'ffmpeg 가 없습니다: sudo apt-get install -y ffmpeg' >&2; exit 2; }
FPS=${FPS:-60}
n=0
while IFS= read -r -d '' d; do
  run=$(dirname "$d")
  [[ ! -e "$run/clip_visual.mp4" ]] || { echo "기존 영상이 있습니다: $run" >&2; exit 2; }
  ffmpeg -nostdin -loglevel error -n -framerate "$FPS" -i "$d/%05d.png" -c:v libx264 -preset veryfast \
    -pix_fmt yuv420p -vf "pad=ceil(iw/2)*2:ceil(ih/2)*2" "$run/clip_visual.mp4"
  [[ -s "$run/clip_visual.mp4" ]] || exit 1
  n=$((n+1))
done < <(find "$1" -type d -name frames_visual -print0)
echo "영상 ${n}개 만들었습니다"
