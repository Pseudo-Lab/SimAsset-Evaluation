# isaac_env: Isaac Sim 검사 실행 (가만히 두기, 낙하, 빗면, 회전)

MuJoCo 검사(`simasset_env/`)와 **같은 시작 자세, 같은 지표, 같은 결과 형식**으로 Isaac Sim 6.2.0에서 검사를 돌립니다.
결과는 검토 도구(`simasset-review audit`, `import`)가 그대로 받습니다.

- 작성: 2026-12-22, 홍주영 (병기님 담당분 대신 진행)
- 출발점: 김건동님 낙하 kit (`matrix.py`, `run.sh`, 2026-12-16 Brev L4에서 실행 확인)
- **확인 범위**는 L4에서 D00048과 머그컵, 빗면 샘플 4종의 시드 0 예비검사입니다. [자세 재생 순서](#자세-재생)를 먼저 확인해 주세요. Isaac 쪽 코드(`common/isaac_scene.py`)는 건동님 kit에서 확인된 API를 따랐고, 그 밖의 부분은 `[미검증]`으로 표시했습니다. 첫 실행은 에셋 1개로 해 주세요.

## 폴더

| 파일 | 하는 일 |
| --- | --- |
| `run.sh` | 일괄 실행. 에셋마다 Isaac 컨테이너를 한 번 켜고 모든 condition × seed를 돌림 |
| `runner.py` | 공통 실행 코드. 실행 목록 만들기, 시작 자세 넣기, 기록, 저장 |
| `tests_isaac/settle.py`, `tests_isaac/drop.py` | 검사별 종료 조건과 지표. MuJoCo `tests/settle.py`, `tests/drop.py`의 `analyse()`를 그대로 옮김 |
| `tests_isaac/incline.py` | 빗면. 장면 좌표, 운동 모드 판정, 지표 ([빗면](#빗면)) |
| `tests_isaac/spin.py`, `common/spin_math.py` | 회전. 시작 확인, 축 이탈 지표, 충돌 형상의 주축 계산. **GPU 실행 전** ([회전](#회전)) |
| `common/isaac_scene.py` | Isaac 전용: 바닥 재질(결합 방식), 에셋 불러오기, 변형 적용, 상태 읽기, 영상 프레임 |
| `common/geometry.py`, `common/mujoco_ref.py` | 자세 계산, MuJoCo 기록 읽기 (numpy만 씀) |
| `common/jitter_metric.py`, `common/settle_detect.py` | MuJoCo 쪽 파일 복사본 (그대로) |
| `conditions.yaml` | 모든 조건 값. 코드에 값을 적지 않고 여기서 읽음 |
| `result_writer.py` | 결과 저장 (summary 13열, timeseries 16열, meta.json) |
| `assets.csv` | 12/29 평가용 실행 목록 32개. 출처는 MinIO `usd/index.csv` 40개이고, 강체가 2개 이상인 8개는 뺌. 경로는 버킷 기준 |
| `assets.example.csv` | 에셋 목록 양식과 열 설명 |
| `encode_videos.sh` | 영상 프레임을 mp4로 묶음 |
| `tools/selfcheck.py`, `tools/fake_scene_check.py` | GPU 없이 하는 점검 (아래) |

## MuJoCo와 같은 점, 다른 점

| 항목 | 내용 |
| --- | --- |
| 시작 자세 | **MuJoCo 기록을 그대로 씀.** 같은 asset·test·condition·seed의 `timeseries.csv` 첫 줄(질량 중심 mm, body 자세). Isaac에서 흔들기를 다시 하지 않음. 넣은 뒤 질량 중심이 MuJoCo와 0.01 mm 넘게 다르면 멈춤. 두 파일의 질량 중심이 달라 시작 높이가 0.5 mm 넘게 어긋나면 충돌 형상 최저점이 MuJoCo와 같은 높이에 오도록 옮기고 `meta.json`의 `start_height`에 남김 |
| 바닥 재질 | 마찰 1, 반발 0, 결합 방식 마찰 `min` · 반발 `max` → 에셋 USD 재질 값이 그대로 쓰임 (12/19 건동님 확인 결과 반영) |
| 시간 간격 | 0.002 s (500 Hz) |
| 종료 조건 | settle 8 s 고정 / drop: 첫 접촉 뒤 안착 + 1.5 s, 상한 8 s (MuJoCo와 같음) |
| 속도 | Isaac API 단위에 기대지 않으려고 자세 차이로 계산. 자유낙하 중에는 반 step(약 10 mm/s) 늦음. 안착 시각은 최대 1~2 step 늦을 수 있음 |
| 접촉 | 접촉 힘 > 1e-4 N (건동님 kit 기준) |
| 관통 깊이 | PhysX 접촉 데이터에서 읽음 `[미검증]`. 못 읽으면 timeseries의 `max_pen`을 0으로 채우고 `meta.json`의 `penetration_source`에 `unavailable`로 남김. 이때 `peak_pen`, `rest_pen`은 summary에 넣지 않음 |
| 대각선 (크기 대비 %) | MuJoCo 기록값을 씀. Isaac 단독 에셋은 충돌 형상 바운딩박스로 계산 |
| 영상 | 시드 0, 640×480, 60 fps, visual만. **카메라는 임시**(옆에서 고정). 강민경님 `camera.py`로 바꿀 자리. collision 영상은 아직 없음 |

## 실행 순서 (Brev 인스턴스에서)

비용 규칙은 `docs/Brev-Isaac-Sim-사용규칙.md`를 따릅니다. **GPU 인스턴스를 켜기 전에 1~3을 노트북에서 끝내 주세요.**

1. **에셋 목록 확인**: `isaac_env/assets.csv`를 그대로 씁니다. 다른 에셋은 `assets.example.csv`를 복사해 새 파일로 만들고 `--assets-csv`로 지정합니다. 에셋마다 한 줄. MuJoCo 결과 폴더 이름과 다르면 `mujoco_asset_id`를 적습니다.
2. **MuJoCo 결과 준비**: 비교할 MuJoCo 결과 묶음(예: MinIO의 `results/<묶음>/`)을 내려받아 한 폴더에 둡니다. 그 안에 `settle/`, `drop/`이 있어야 합니다.
3. **계획 확인 (GPU 불필요)**:
   ```bash
   pip install numpy pyyaml
   bash isaac_env/run.sh --assets-root ~/assets --mujoco-root ~/mujoco_results --dry-run
   ```
   에셋마다 `PLAN ... jobs=30 missing_mujoco=0`이 나와야 합니다 (settle 10 + drop 2조건 × 10). 빠진 기록이 있으면 여기서 멈춥니다.
4. **인스턴스 켜기**: 채널에 이름과 종료 예정 시각을 남기고, L4에서 건동님 `brev/README.md`의 호환성 검사까지 합니다.
5. **에셋 1개로 먼저**:
   ```bash
   ACCEPT_EULA=Y bash isaac_env/run.sh --assets-root ~/assets --mujoco-root ~/mujoco_results --assets D00048 --no-video
   ```
   `results/logs/D00048.log` 끝에 `DONE {"ok": ...}`가 나오는지, `MATERIALS`와 `SURFACE` 줄의 재질 값이 맞는지 봅니다.
6. **전체**: `--assets all`. 에셋 하나에 걸린 시간(로그의 `DONE ... (초)`)으로 전체 시간을 먼저 계산해 보고 돌려 주세요.
7. **영상 묶기**: 촬영을 끈 경우 아래 자세 재생 절차로 별도 폴더에 프레임을 만든 뒤 해당 폴더를 지정합니다. 예시: `bash isaac_env/encode_videos.sh results/replay/isaac_sim-6.2.0-native-r1-YYYYMMDD` (ffmpeg 필요)
8. **점검**: `simasset-review audit results/isaac_sim-6.2.0-native-r1-YYYYMMDD`
9. **내려받고 Stop**: 결과를 내 컴퓨터로 받고 Brev에서 Stop, Stopped 확인. 이틀 넘게 안 쓰면 Delete.

옵션: `--tests settle` (하나만), `--seeds 0-2`, `--variant r0`, `--repeat 2`, `--date 20261222` (같은 묶음에 모으려면 고정), `--no-video`

## GPU 없이 한 점검 (2026-12-22)

| 점검 | 방법 | 결과 |
| --- | --- | --- |
| 지표 이식 | MuJoCo 결과(샘플 블록 2종, settle·drop, seed 3개) 시계열을 Isaac 판 `analyse()`에 넣어 MuJoCo summary와 비교 | 실행 18개, 값 150개 모두 일치 (6자리 반올림 범위) |
| 실행 흐름 | Isaac 장면 대신 MuJoCo로 만든 가짜 장면을 `runner.py`에 끼워 실행 | status 9개 모두 같음. 안착 시각 최대 1 step, 미끄러짐 0.001 mm, 튀어 오름 0.005 mm 차이 |
| 결과 형식 | 위 결과를 `simasset-review audit` (건동님 `feature/isaac-result-compat` 브랜치)로 점검 | 9개 모두 valid, `ready_for_import: true` |
| 자세 변환 | 질량 중심 ↔ body 원점 왕복 1000회 | 오차 2e-16 m |

다시 돌리려면:
```bash
python3 isaac_env/tools/selfcheck.py <MuJoCo 결과 폴더>
python3 isaac_env/tools/fake_scene_check.py simasset_env <MuJoCo 결과 폴더> simasset_env/assets/samples/block_mu03.xml /tmp/fake
```

## GPU에서 처음 확인할 것

1. 바닥 결합 방식이 실제로 써지는지 (`SURFACE` 로그, `set_combine_modes`)
2. `RigidPrim`의 `contact_filter_prim_paths_expr`, `get_contact_force_data`가 6.2.0에서 동작하는지 (관통 깊이). 안 되면 자동으로 접촉 힘만 씀
3. 충돌 형상 바운딩박스(`BBoxCache`)가 나오는지. Isaac 단독 에셋의 시작 높이에만 씀
4. 같은 프로세스에서 여러 seed를 돌릴 때 `world.reset()`이 매번 같은 조건을 만드는지. 건동님 실험에서 반복 40쌍 중 5쌍이 달랐던 문제와 관련 있음. `--repeat 2`로 따로 돌려 비교
5. 영상 프레임 저장 시간. 너무 오래 걸리면 `--no-video`로 수치만 먼저

## 아직 없는 것

- collision 영상, 카메라 모듈 (강민경님)
- 그리퍼 (선택, 보류)

## 자세 재생

NVIDIA SimReady처럼 단일 강체의 충돌 형상이 USD 인스턴스 안에 있는 경우도 탐색합니다. 재생 중에는 읽기 전용인 인스턴스 내부 형상을 직접 수정하지 않고, 상위 강체의 물리 동작을 끄고 기록된 자세를 적용합니다. 여러 강체를 함께 재생하는 기능은 포함하지 않습니다.

미정지(`unsettled`) 영상도 확인할 수 있습니다. 마지막 장면이 멈춰 보이면 시계열의 선속도와 각속도를 함께 확인하세요. CSV 각속도는 °/s이므로 벡터 크기를 rad/s로 환산한 뒤 `conditions.yaml`의 기준과 비교합니다. 발산(`diverged`)은 영상 생성 대상에서 제외하고 원본 요약과 진단 기록을 보존합니다.

Linux에서 컨테이너 실행 계정이 UID 1234와 다르면 호스트에 ACL 도구(`setfacl`)가 필요합니다. Python 환경에 NumPy, PyYAML, Pillow를 준비합니다.

실시간 촬영은 첫 프레임 다음 물리 스텝 수가 맞지 않아 중단된 사례가 있습니다. **먼저 물리를 계산한 뒤 별도 재생으로 촬영**하는 순서를 권장합니다. 아래는 D00048 기본 낙하 시드 0 예시입니다. 입력 폴더와 CSV 경로를 실제 환경에 맞추고, 같은 날짜·조건·반복 번호를 유지합니다. 고정 Isaac Sim 6.2.0 이미지를 미리 준비하고 새 출력 경로를 사용합니다.

```bash
args=(--assets-root ./inputs/assets --mujoco-root ./inputs/reference
      --assets-csv ./inputs/assets-paired.csv --assets D00048
      --tests drop --condition base --seeds 0 --date 20261227)
bash isaac_env/run.sh "${args[@]}" --out results/physics --no-video --dry-run
ACCEPT_EULA=Y bash isaac_env/run.sh "${args[@]}" --out results/physics --no-video
```

`results/physics`의 `summary.csv` 상태와 `timeseries.csv`, `meta.json`, `body_poses.npz`를 확인하고 원본을 백업합니다. 재생은 `ok` 또는 `unsettled`인 실행만 받습니다. 이전 결과에 강체 자세 파일이 없으면 이 버전으로 물리 계산부터 다시 시작합니다.

```bash
bash isaac_env/run.sh "${args[@]}" --out results/replay --replay-from results/physics --dry-run
ACCEPT_EULA=Y bash isaac_env/run.sh "${args[@]}" --out results/replay --replay-from results/physics
bash isaac_env/encode_videos.sh results/replay/isaac_sim-6.2.0-native-r1-20261227
```

원본은 읽기 전용으로 연결됩니다. 재생은 저장된 강체 원점(m)과 회전(wxyz)을 정적 장면에 적용합니다. `replay.json`에서 프레임별 실제 표본 시각과 원본 자세 해시를 확인하세요. 영상은 **파생 재생**으로 표시하고 별도 보관합니다. 실패하면 부분 PNG와 로그를 보존하고 다른 출력 폴더에서 재시도합니다.

### 영상이 생성되지 않을 때

- 재생은 Linux의 `flock`을 사용합니다. 같은 이미지로 다시 실행하면 `${XDG_CACHE_HOME:-$HOME/.cache}/simasset/kit-<이미지 해시>`를 재사용합니다. 동시 실행은 서로 다른 절대 경로로 `XDG_CACHE_HOME`을 지정하세요. 셰이더 하위 폴더만 연결하면 상위 폴더에 `DerivedDataCache`를 만들 수 없는 경우가 있습니다.
- 재생 출력의 `logs/<asset_id>.log`에서 `RGB_WAIT`를 찾으세요. RGB 데이터가 비면 같은 자세에서 첫 프레임은 180초, 이후는 5초를 기준으로 재시도합니다. 렌더 호출 자체가 멈추면 바깥쪽 `--timeout`이 적용됩니다. 반복 실패 시 캐시 권한과 렌더러 초기화 로그를 확인하고 해당 실행만 새 출력 폴더에서 재생하세요.
- 인코딩은 `replay.json` 또는 직접 촬영한 `meta.json`과 PNG 개수·번호를 대조합니다. 완료 기록이 없거나 프레임이 빠진 경우 나머지 영상은 계속 만들고 마지막에 종료 코드 1을 반환합니다. 기존 MP4는 보존합니다. 예비 실험의 임시 보완으로 영상 11개를 복구했고, 새 L4에서 빗면 2건을 다시 재생해 각각 99·113프레임을 확인했습니다. 12월 29일에는 `357e21b`로 신규 10종의 시드 0 검사 40건을 실행하고 자세 재생 영상 40개를 끝까지 디코딩했습니다. 이후 추가한 관절체·연체 `result.json` 인코딩 검사는 로컬에서 확인했습니다.

## 빗면

L4 예비검사에서 샘플 4종의 시드 0은 순서대로 미끄러짐(block_mu03, block_mu05), 넘어짐(block_badcom), 굴러감(sphere)이었습니다. 구는 검사 종료 시점에도 움직였습니다. 새 환경에서는 이 네 건부터 확인해 주세요.

```bash
args=(--assets-root ./inputs/assets --mujoco-root ./inputs/reference --assets-csv ./inputs/assets_samples.csv
      --tests incline --seeds 0 --date YYYYMMDD)      # 0도만 추가로 돌릴 때는 --condition base
bash isaac_env/run.sh "${args[@]}" --out results/incline-physics --no-video --dry-run
ACCEPT_EULA=Y bash isaac_env/run.sh "${args[@]}" --out results/incline-physics --no-video
ACCEPT_EULA=Y bash isaac_env/run.sh "${args[@]}" --out results/incline-replay --replay-from results/incline-physics
```

- 장면이 달라 `settle`, `drop`과 함께 돌릴 수 없습니다. 실시간 촬영도 막아 두었습니다.
- 조건은 `base`(0°)와 `yaw90`(90° 돌려 놓기) 두 개입니다. 빗면 각도는 둘 다 45°입니다. `base`는 GPU에서 아직 돌리지 않았습니다.
- 시작 자세는 MuJoCo의 같은 조건 기록 첫 줄입니다. Isaac 단독 에셋은 평평한 바닥에서 먼저 안착시킨 뒤 빗면에 올립니다.
- `on_ramp`, `on_floor`는 상대별 접촉 힘으로 나눕니다. 접촉을 읽지 못하면 그 실행은 `error`로 끝납니다.
- `mu_applied`는 에셋 USD의 동마찰입니다. 정지마찰은 `meta.json`의 `friction_applied`에 남깁니다. 마찰이 다른 MuJoCo 결과와 미끄러짐을 비교하면 엔진 차이와 재질 차이가 섞입니다.
- 영상은 에셋을 따라가는 카메라로 만듭니다. 충돌 형상 영상은 없습니다.

GPU 없이 하는 점검: `python3 isaac_env/tools/incline_check.py simasset_env <빈 폴더>` (MuJoCo 4.0.1 필요). 두 방향 88건의 상태와 운동 모드가 모두 같아야 합니다.

## 회전

무중력에서 에셋을 2회전/s로 돌려 파일에 적힌 관성(무게 분포)이 형상과 맞는지 봅니다. **GPU에서는 아직 돌리지 않았습니다.** 에셋 1개로 먼저 확인해 주세요.

```bash
args=(--assets-root ./inputs/assets --mujoco-root ./inputs/reference --assets-csv isaac_env/assets.csv
      --tests spin --seeds 0 --date YYYYMMDD)
bash isaac_env/run.sh "${args[@]}" --out results/spin-physics --no-video --dry-run
ACCEPT_EULA=Y bash isaac_env/run.sh "${args[@]}" --out results/spin-physics --no-video --assets <에셋 1개>
ACCEPT_EULA=Y bash isaac_env/run.sh "${args[@]}" --out results/spin-replay --replay-from results/spin-physics --assets <에셋 1개>
```

- 최소축(`geom_axis_min`)과 최대축(`geom_axis_max`)만 돌립니다. 중간축은 정상 에셋도 뒤집혀 판정에 쓰지 않습니다. 정상 블록에서 뒤집히는지로 설정을 확인할 때만 `--condition geom_axis_mid`를 붙입니다.
- MuJoCo 기록이 있는 에셋은 `spin/` 기록의 `meta.json`에서 회전축과 각속도를 가져옵니다. `--mujoco-root`에 `spin/` 폴더가 있어야 합니다. Isaac 단독 에셋은 USD 충돌 형상으로 같은 규칙의 축을 계산합니다.
- 5 step 뒤 각속도와 질량 중심을 확인해 `SPIN_START`로 남깁니다. 중력이 남아 있거나 속도 단위가 다르면 그 실행은 `error`로 끝납니다.
- PhysX 설정 두 가지를 바꿉니다. 회전 감쇠를 0으로 두고(기본값 0.05는 8초 뒤 속도를 약 2/3로 줄임), 자이로 힘을 켭니다(끄면 관성이 틀려도 축이 벗어나지 않음). 에셋 파일에 딸린 물리 장면은 끕니다. 그 장면의 중력이 남기 때문입니다.
- **USD에 관성이 없는 에셋은 거의 항상 통과합니다.** PhysX가 충돌 형상으로 계산하기 때문입니다. `meta.json`의 `inertia_authored`가 `false`이고 `summary.csv`에 `note`가 남습니다.
- `expected_stable`이 `undefined`인 축은 형상이 둥글어 정상 에셋도 벗어나므로 비교에서 뺍니다.
- 접촉이 없는 검사입니다. 두 엔진의 결과가 다르면 USD와 MJCF의 관성 값(`inertia_ratio`)부터 비교하세요.

GPU 없이 하는 점검은 `python3 isaac_env/tools/spin_check.py simasset_env <빈 폴더> [usd 파일 ...]`입니다(리눅스, 필요한 패키지는 파일 첫머리). 2026-12-29에 정상 블록과 관성을 틀리게 적은 블록 2종의 세 축 9건에서 90° 초과 여부가 MuJoCo와 모두 같았습니다.

## 조건 파일이 바뀐 뒤의 재생

2026-12-29에 빗면 `base`와 `spin`을 더해 `conditions.yaml`의 파일 해시가 바뀌었습니다. 결과 지문(`common_hash`)은 그대로입니다. 그 전에 계산한 물리 결과로 영상을 다시 만들려면 당시 커밋의 `isaac_env`를 쓰세요.
