#!/usr/bin/env bash
# 관절체·연체 검사를 Isaac Sim 컨테이너에서 돌립니다 (GPU 인스턴스). 이미지와 권한 방식은 isaac_env/run.sh 와 같습니다.
#
#   ACCEPT_EULA=Y bash isaac_env_extra/run.sh --assets-root ~/assets --assets-csv ~/assets_extra.csv --out ~/results_extra
#   옵션: --assets A,B  --tests settle,drop,joint  --seeds 0  --no-video  --timeout 1800
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); BASE=$(cd "$HERE/../isaac_env" && pwd)
ROOT=""; CSV=""; OUT="$PWD/results_extra"; LIST=all; TIMEOUT=1800; EXTRA=()
while [[ $# -gt 0 ]]; do
  case "$1" in
    --assets-root) ROOT=$(cd "$2" && pwd); shift 2;;
    --assets-csv) CSV=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); shift 2;;
    --out) mkdir -p "$2"; OUT=$(cd "$2" && pwd); shift 2;;
    --assets) LIST="$2"; shift 2;;
    --tests|--seeds) EXTRA+=("$1" "$2"); shift 2;;
    --no-video) EXTRA+=("$1"); shift;;
    --timeout) TIMEOUT="$2"; shift 2;;
    *) echo "모르는 옵션: $1" >&2; exit 2;;
  esac
done
[[ -n "$ROOT" && -f "$CSV" ]] || { echo '--assets-root 와 --assets-csv 가 필요합니다' >&2; exit 2; }
[[ "${ACCEPT_EULA:-}" == Y ]] || { echo 'NVIDIA 약관을 확인한 뒤 ACCEPT_EULA=Y 를 붙여 실행하세요' >&2; exit 3; }
command -v nvidia-smi >/dev/null || { echo 'GPU 인스턴스에서 실행하세요' >&2; exit 3; }
IMAGE=$(grep -E '^[[:space:]]*image:' "$BASE/conditions.yaml" | head -1 | sed -E 's/.*"([^"]+)".*/\1/')
[[ "$IMAGE" == *@sha256:* ]] || { echo "conditions.yaml 의 engine.image 에 digest 가 없습니다" >&2; exit 2; }

mkdir -p "$OUT/logs"
WORK=$(mktemp -d "$OUT/.work-XXXX"); trap 'rm -rf "$WORK"' EXIT
cp -r "$BASE" "$WORK/isaac_env"; cp -r "$HERE" "$WORK/isaac_env_extra"; cp "$CSV" "$WORK/assets_extra.csv"
python3 -c "import yaml,json;json.dump(yaml.safe_load(open('$BASE/conditions.yaml',encoding='utf-8')),open('$WORK/conditions.json','w'),ensure_ascii=False)" \
  || { echo 'PyYAML 이 필요합니다: pip install pyyaml' >&2; exit 2; }
if [[ $(id -u) != 1234 ]]; then
  command -v setfacl >/dev/null || { echo 'setfacl 이 필요합니다' >&2; exit 4; }
  setfacl -m u:1234:rwx "$OUT" "$OUT/logs"; setfacl -R -m u:1234:rX "$WORK"
fi
if [[ "$LIST" == all ]]; then
  mapfile -t IDS < <(python3 -c "
import csv,sys
for r in csv.DictReader(open(sys.argv[1],encoding='utf-8-sig')):
    a=(r.get('asset_id') or '').strip()
    if a and not a.startswith('#'): print(a)" "$CSV")
else IFS=',' read -r -a IDS <<< "$LIST"; fi

fail=0
for id in "${IDS[@]}"; do
  log="$OUT/logs/$id.log"
  [[ ! -e "$log" ]] || { echo '기존 로그가 있습니다. 새 --out 경로를 지정하세요.' >&2; exit 2; }
  if timeout --kill-after=20s "$TIMEOUT" docker run --cidfile "$WORK/$id.cid" --rm --network none --pull never --no-healthcheck \
      --gpus all -u 1234:1234 -e ACCEPT_EULA -e PYTHONDONTWRITEBYTECODE=1 --entrypoint bash \
      -v "$WORK:/work:ro" -v "$ROOT:/assets:ro" -v "$OUT:/results:rw" "$IMAGE" \
      ./python.sh /work/isaac_env_extra/run_extra.py --engine isaac --assets "$id" --assets-csv /work/assets_extra.csv \
      --assets-root /assets --conditions /work/conditions.json --out /results "${EXTRA[@]}" > "$log" 2>&1 \
      && grep -qE '^(RESULTS |PLAN 0$)' "$log"; then
    echo "DONE $id $(grep -E '^RESULTS ' "$log" | tail -1)"
  else
    fail=$((fail+1)); echo "FAIL $id 로그: $log"
    [[ -s "$WORK/$id.cid" ]] && docker stop --timeout 10 "$(cat "$WORK/$id.cid")" >/dev/null 2>&1 || true
  fi
done
if command -v ffmpeg >/dev/null; then              # 프레임을 영상으로
  FPS=$(python3 -c "import json;print(json.load(open('$WORK/conditions.json'))['video']['fps'])")
  while IFS= read -r d; do
    ffmpeg -nostdin -loglevel error -n -framerate "$FPS" -i "$d/%05d.png" -c:v libx264 -crf 18 -pix_fmt yuv420p "$(dirname "$d")/clip_visual.mp4" || true
  done < <(find "$OUT" -type d -name frames_visual)
else echo 'ffmpeg 이 없어 영상은 만들지 않았습니다 (frames_visual 에 그림은 있음)'; fi
echo "끝: 실패 $fail. 결과를 내려받은 뒤 Brev 에서 Stop 하세요"
[[ $fail -eq 0 ]]
