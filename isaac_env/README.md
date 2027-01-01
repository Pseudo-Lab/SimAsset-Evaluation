# isaac_env: Isaac Sim 검사 실행 (가만히 두기, 낙하)

MuJoCo 검사(`simasset_env/`)와 **같은 시작 자세, 같은 지표, 같은 결과 형식**으로 Isaac Sim 6.2.0에서 검사를 돌립니다.
결과는 검토 도구(`simasset-review audit`, `import`)가 그대로 받습니다.

- 작성: 2026-12-22, 홍주영 (병기님 담당분 대신 진행)
- 출발점: 김건동님 낙하 kit (`matrix.py`, `run.sh`, 2026-12-16 Brev L4에서 실행 확인)
- **상태: 초안. GPU에서 아직 한 번도 돌리지 않았습니다.** Isaac 쪽 코드(`common/isaac_scene.py`)는 건동님 kit에서 확인된 API를 따랐고, 그 밖의 부분은 `[미검증]`으로 표시했습니다. 첫 실행은 에셋 1개로 해 주세요.

## 폴더

| 파일 | 하는 일 |
| --- | --- |
| `run.sh` | 일괄 실행. 에셋마다 Isaac 컨테이너를 한 번 켜고 모든 condition × seed를 돌림 |
| `runner.py` | 공통 실행 코드. 실행 목록 만들기, 시작 자세 넣기, 기록, 저장 |
| `tests_isaac/settle.py`, `tests_isaac/drop.py` | 검사별 종료 조건과 지표. MuJoCo `tests/settle.py`, `tests/drop.py`의 `analyse()`를 그대로 옮김 |
| `common/isaac_scene.py` | Isaac 전용: 바닥 재질(결합 방식), 에셋 불러오기, 변형 적용, 상태 읽기, 영상 프레임 |
| `common/geometry.py`, `common/mujoco_ref.py` | 자세 계산, MuJoCo 기록 읽기 (numpy만 씀) |
| `common/jitter_metric.py`, `common/settle_detect.py` | MuJoCo 쪽 파일 복사본 (그대로) |
| `conditions.yaml` | 모든 조건 값. 코드에 값을 적지 않고 여기서 읽음 |
| `result_writer.py` | 결과 저장 (summary 13열, timeseries 16열, meta.json) |
| `assets.example.csv` | 에셋 목록 양식. `assets.csv`로 복사해서 채움 |
| `encode_videos.sh` | 영상 프레임을 mp4로 묶음 |
| `tools/selfcheck.py`, `tools/fake_scene_check.py` | GPU 없이 하는 점검 (아래) |

## MuJoCo와 같은 점, 다른 점

| 항목 | 내용 |
| --- | --- |
| 시작 자세 | **MuJoCo 기록을 그대로 씀.** 같은 asset·test·condition·seed의 `timeseries.csv` 첫 줄(질량 중심 mm, body 자세). Isaac에서 흔들기를 다시 하지 않음. 넣은 뒤 질량 중심이 MuJoCo와 0.01 mm 넘게 다르면 멈춤 |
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

1. **에셋 목록 만들기**: `cp isaac_env/assets.example.csv isaac_env/assets.csv` 후 에셋마다 한 줄. MuJoCo 결과 폴더 이름과 다르면 `mujoco_asset_id`를 적습니다.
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
   ACCEPT_EULA=Y bash isaac_env/run.sh --assets-root ~/assets --mujoco-root ~/mujoco_results --assets D00048
   ```
   `results/logs/D00048.log` 끝에 `DONE {"ok": ...}`가 나오는지, `MATERIALS`와 `SURFACE` 줄의 재질 값이 맞는지 봅니다.
6. **전체**: `--assets all`. 에셋 하나에 걸린 시간(로그의 `DONE ... (초)`)으로 전체 시간을 먼저 계산해 보고 돌려 주세요.
7. **영상 묶기**: `bash isaac_env/encode_videos.sh results/isaac_sim-6.2.0-native-r1-YYYYMMDD` (ffmpeg 필요)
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

- 빗면(incline): 강민경님 `incline.py`가 `tests_isaac/`에 붙을 자리 (`runner.py`의 `SPECS`)
- collision 영상, 카메라 모듈 (강민경님)
- 그리퍼 (선택, 보류)
