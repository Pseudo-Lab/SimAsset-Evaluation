#!/usr/bin/env bash
# Isaac Sim 일괄 실행 (Brev 인스턴스에서)
#
# 에셋마다 Isaac 컨테이너를 한 번 켜고, 고른 검사의 모든 condition × seed 를 돌립니다.
# 이미지와 실행 방식(uid 1234, setfacl)은 김건동님 kit(brev/run.sh, run.sh)를 따랐습니다.
#
# 사용 예
#   1) GPU 없이 먼저 확인 (노트북이나 인스턴스에서, Isaac 안 켬)
#      bash isaac_env/run.sh --assets-root ~/assets --mujoco-root ~/mujoco_results --dry-run
#   2) 에셋 1개 실제 실행
#      ACCEPT_EULA=Y bash isaac_env/run.sh --assets-root ~/assets --mujoco-root ~/mujoco_results --assets D00048
#   3) 전체 (assets.csv 의 모든 에셋)
#      ACCEPT_EULA=Y bash isaac_env/run.sh --assets-root ~/assets --mujoco-root ~/mujoco_results --assets all
#
# 옵션: --tests settle,drop (incline 과 spin 은 각각 따로)  --variant native  --repeat 1  --date 20261222  --seeds 0-9  --no-video
#       --out ~/results  --assets-csv isaac_env/assets.csv  --timeout 1800
#
# 끝나면: bash isaac_env/encode_videos.sh <묶음 폴더>  → 결과 내려받기 → Brev Stop (켜 두면 계속 과금)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)

ASSETS_ROOT=""; MUJOCO_ROOT=""; OUT="$PWD/results"; ASSETS_CSV="$HERE/assets.csv"
REPLAY_ROOT=""; ASSET_LIST="all"; TESTS="settle,drop"; EXTRA=(); DRY=0; TIMEOUT=1800; DATE=$(date -u +%Y%m%d)
while [[ $# -gt 0 ]]; do
  case "$1" in
    --assets-root) ASSETS_ROOT=$(cd "$2" && pwd); shift 2;;
    --mujoco-root) MUJOCO_ROOT=$(cd "$2" && pwd); shift 2;;
    --out) mkdir -p "$2"; OUT=$(cd "$2" && pwd); shift 2;;
    --assets-csv) ASSETS_CSV=$(cd "$(dirname "$2")" && pwd)/$(basename "$2"); shift 2;;
    --assets) ASSET_LIST="$2"; shift 2;;
    --tests) TESTS="$2"; shift 2;;
    --date) DATE="$2"; shift 2;;
    --timeout) TIMEOUT="$2"; shift 2;;
    --variant|--repeat|--seeds|--condition) EXTRA+=("$1" "$2"); shift 2;;
    --replay-from) REPLAY_ROOT=$(cd "$2" && pwd); shift 2;;
    --no-video) EXTRA+=("$1"); shift;;
    --dry-run) DRY=1; shift;;
    *) echo "모르는 옵션: $1" >&2; exit 2;;
  esac
done
[[ -n "$ASSETS_ROOT" && -n "$MUJOCO_ROOT" ]] || { echo '--assets-root 와 --mujoco-root 가 필요합니다' >&2; exit 2; }
[[ -f "$ASSETS_CSV" ]] || { echo "에셋 목록이 없습니다: $ASSETS_CSV (assets.example.csv 를 복사해 만드세요)" >&2; exit 2; }

IMAGE=$(grep -E '^[[:space:]]*image:' "$HERE/conditions.yaml" | head -1 | sed -E 's/.*"([^"]+)".*/\1/')
[[ "$IMAGE" == *@sha256:* ]] || { echo "conditions.yaml 의 engine.image 에 digest 가 없습니다: $IMAGE" >&2; exit 2; }

# 에셋 목록
if [[ "$ASSET_LIST" == all ]]; then
  mapfile -t IDS < <(python3 - "$ASSETS_CSV" <<'PY'
import csv,sys
for r in csv.DictReader(open(sys.argv[1],encoding='utf-8')):
    a=(r.get('asset_id') or '').strip()
    if a and not a.startswith('#'): print(a)
PY
)
else
  IFS=',' read -r -a IDS <<< "$ASSET_LIST"
fi
echo "에셋 ${#IDS[@]}개, 검사 $TESTS, 날짜 $DATE, 이미지 $IMAGE"

HOST_REPLAY=(); REPLAY_MOUNT=(); REPLAY_ARG=()
if [[ -n "$REPLAY_ROOT" ]]; then
  [[ "$OUT/" != "$REPLAY_ROOT/"* && "$REPLAY_ROOT/" != "$OUT/"* ]] || { echo '재생 결과는 원본과 분리하세요.' >&2; exit 2; }
  HOST_REPLAY=(--replay-from "$REPLAY_ROOT")
  REPLAY_MOUNT=(-v "$REPLAY_ROOT:/recording:ro")
  REPLAY_ARG=(--replay-from /recording)
fi
mkdir -p "$OUT"    # --out 을 안 주면 결과 폴더가 없을 수 있음

# 1) 계획 확인 (Isaac 없이). 하나라도 실패하면 GPU 쓰기 전에 멈춤
for id in "${IDS[@]}"; do
  python3 "$HERE/runner.py" --dry-run --asset "$id" --tests "$TESTS" --date "$DATE" "${EXTRA[@]}" \
    --conditions "$HERE/conditions.yaml" --assets-csv "$ASSETS_CSV" --assets-root "$ASSETS_ROOT" \
    --mujoco-root "$MUJOCO_ROOT" --out-root "$OUT" "${HOST_REPLAY[@]}" | sed -n 1p
done
[[ $DRY -eq 1 ]] && { echo '계획 확인만 했습니다 (--dry-run)'; exit 0; }

# 2) 실제 실행
[[ "${ACCEPT_EULA:-}" == Y ]] || { echo 'NVIDIA 약관을 확인한 뒤 ACCEPT_EULA=Y 를 붙여 실행하세요' >&2; exit 3; }
command -v nvidia-smi >/dev/null || { echo 'GPU 인스턴스에서 실행하세요' >&2; exit 3; }
python3 -c "import yaml,json;json.dump(yaml.safe_load(open('$HERE/conditions.yaml',encoding='utf-8')),open('$OUT/conditions.json','w'),ensure_ascii=False)" \
  || { echo 'PyYAML 이 필요합니다: pip install pyyaml' >&2; exit 2; }
if [[ -n "$REPLAY_ROOT" ]]; then
  # 하위 셰이더 폴더만 연결하면 상위 폴더가 root 소유가 되어 DerivedDataCache 생성이 실패합니다.
  cache="${XDG_CACHE_HOME:-$HOME/.cache}/simasset/kit-${IMAGE##*@sha256:}"
  command -v flock >/dev/null || { echo '재생 캐시 잠금에 flock이 필요합니다.' >&2; exit 4; }
  mkdir -p "$cache"
  cache=$(cd "$cache" && pwd)
  exec 9>"$cache.lock"
  flock -n 9 || { echo '재생 캐시 사용 중입니다. 동시 실행은 XDG_CACHE_HOME을 분리하세요.' >&2; exit 2; }
  if [[ $(id -u) != 1234 ]]; then
    setfacl -m u:1234:rwx "$cache"
  fi
  REPLAY_MOUNT+=(-v "$cache:/isaac-sim/kit/cache:rw")
fi
WORK=$(mktemp -d "$OUT/.work-XXXX")
cp -r "$HERE"/. "$WORK"/ && cp "$OUT/conditions.json" "$WORK/conditions.json" && cp "$ASSETS_CSV" "$WORK/assets.csv"
mkdir -p "$OUT/logs"
if [[ $(id -u) != 1234 ]]; then
  command -v setfacl >/dev/null || { echo 'setfacl 이 필요합니다' >&2; exit 4; }
  setfacl -m u:1234:rwx "$OUT" "$OUT/logs"
  setfacl -R -m u:1234:rX "$WORK"
fi
nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv > "$OUT/logs/gpu.csv"
echo "$IMAGE" > "$OUT/logs/image.txt"

HARNESS_COMMIT=${HARNESS_COMMIT:-$(git -C "$HERE" rev-parse --short HEAD 2>/dev/null || true)}
HARNESS_DIRTY=${HARNESS_DIRTY:-$( [[ -n "$HARNESS_COMMIT" ]] && { [[ -n "$(git -C "$HERE" status --porcelain -- . 2>/dev/null)" ]] && echo true || echo false; } || echo "")}
export HARNESS_COMMIT HARNESS_DIRTY
ok=0; fail=0; start_all=$(date +%s)
for id in "${IDS[@]}"; do
  s=$(date +%s)
  [[ ! -e "$OUT/logs/$id.log" ]] || { echo '기존 로그가 있습니다. 새 --out 경로를 지정하세요.' >&2; exit 2; }
  echo "[$(date -u +%H:%M:%S)] START $id"
  cidfile="$WORK/$id.cid"
  if timeout --kill-after=20s "$TIMEOUT" docker run --cidfile "$cidfile" --rm --network none --pull never --no-healthcheck --gpus all -u 1234:1234 -e ACCEPT_EULA \
      -e PYTHONDONTWRITEBYTECODE=1 -e HARNESS_COMMIT -e HARNESS_DIRTY --entrypoint bash \
      "${REPLAY_MOUNT[@]}" -v "$WORK:/work:ro" -v "$ASSETS_ROOT:/assets:ro" -v "$MUJOCO_ROOT:/mujoco:ro" -v "$OUT:/results:rw" \
      "$IMAGE" ./python.sh /work/runner.py --asset "$id" --tests "$TESTS" --date "$DATE" "${EXTRA[@]}" \
      --conditions /work/conditions.yaml --assets-csv /work/assets.csv "${REPLAY_ARG[@]}" \
      > "$OUT/logs/$id.log" 2>&1; then
    rc=0
  else
    rc=$?
    if [[ -s "$cidfile" ]]; then
      docker stop --timeout 10 "$(cat "$cidfile")" >> "$OUT/logs/$id.log" 2>&1 || true
    fi
  fi
  echo "$rc" > "$OUT/logs/$id.exit"
  if [[ $rc -eq 0 ]] && grep -q '^RESULTS ' "$OUT/logs/$id.log"; then
    ok=$((ok+1)); echo "[$(date -u +%H:%M:%S)] DONE $id ($(( $(date +%s)-s ))s) $(grep '^RESULTS ' "$OUT/logs/$id.log" | tail -1)"
  else
    fail=$((fail+1)); echo "[$(date -u +%H:%M:%S)] FAIL $id ($(( $(date +%s)-s ))s) exit=$rc 로그: $OUT/logs/$id.log"
  fi
done
rm -rf "$WORK"
echo "끝: 성공 $ok, 실패 $fail, 총 $(( ($(date +%s)-start_all)/60 ))분"
[[ $fail -eq 0 ]] || { echo '실패한 에셋이 있습니다. 위 로그를 확인하세요' >&2; exit 1; }
echo '다음: bash isaac_env/encode_videos.sh <묶음 폴더> → 결과 내려받기 → Brev 에서 Stop (Stopped 확인)'
