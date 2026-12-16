# SimAsset 검사 실행 환경 (검사환경 공통규약 v4 기준)

검사환경 공통규약의 코드 구조(9장)를 따른 MuJoCo 검사 모음입니다. 지금 들어 있는 검사는 빗면(incline), 가만히 두기(settle), 떨어뜨리기(drop), 스핀(spin), 집어서 옮기기(pick), 홈 검사(probe) 6개입니다.

2026-12-07: 강민경 홈 검사 키트(probe_kit, 규약 v3)를 v4 공통 코드로 옮겼습니다 (`tests/probe.py`). 원본 MJCF 를 그대로 넣고, condition 은 `decomposed`(파일의 충돌 형상 그대로), `single_hull`(충돌 꼭짓점 전체의 볼록 껍질 하나, 실행할 때 만듦) 두 개입니다. 구멍은 visual geom 에 위에서 광선을 쏴서 찾고, 위로 열린 구멍이 없으면 `not_applicable` 입니다. 키트 샘플(머그·그릇·꽉 찬 원통, seed 10)에서 부록 D 와 같은 결과(분해본 10/10 통과, 단일 껍질 0/10, 원통 not_applicable, 머그 peak_pen 4.74 mm)를 확인했습니다.

2026-12-01 (v4.4): 채병기님 집어 옮기기 검사를 v4 공통 코드로 옮겼습니다. 그리퍼는 ROBOTIS RH-P12-RN(벌림 106 mm), OnRobot RG6(160 mm) 두 개이고 condition 이 `rhp12_106`, `rg6_160` 입니다. 손바닥과 손가락 몸통을 충돌 형상으로 바꾸고, 그리퍼가 처지지 않게 중력 보상을 넣었습니다.

2026-12-05: 모든 결과에 공통 설정 도장 `common_version`, `common_hash` 가 찍힙니다 (공통규약 v4 7장). `summary.csv` 는 13열이고 `meta.json` 에도 들어갑니다. `common/` 이나 `config.yaml` 의 `common:` 부분을 고치면 `common_hash` 가 바뀌고, 사람이 정하는 번호는 `common/VERSION` 에 적습니다. **`common_hash` 가 같은 결과끼리만 비교합니다.**

v4 에서 바뀐 것: 결과 폴더가 `results/{test}/{asset_id}/{material}_{condition}_seed{n}/` 입니다. 조건이 하나뿐인 검사는 condition 이 `base` 입니다 (빗면 포함). status 에 `not_applicable` 이 추가됐고, meta.json 에 `git_dirty` 가 기록됩니다.

`asset_id` 는 버킷 구조 `assets/{asset_id}/` 아래 에셋이면 그 폴더 이름입니다 (예: `assets/palatial_d00054-bowl-593240/…/model.xml` → `palatial_d00054-bowl-593240`, `assets/libero_ketchup/ketchup.xml` → `libero_ketchup`). 파일 이름이 폴더 이름으로 시작하면(변환 도구가 만든 `{asset_id}.xml`, `{asset_id}_sim.xml`) 파일 이름을 씁니다 (예: `assets/palatial_d00073-bowl-strain-599a5f/…/palatial_d00073-bowl-strain-599a5f_sim.xml` → `palatial_d00073-bowl-strain-599a5f_sim`). 하네스 샘플(`assets/samples/*.xml`)과 그 밖의 파일은 XML 파일 이름입니다.

아래 1장(설치) 의 `incline_env` 는 `simasset_env` 로 바꿔 읽으세요.

## 1. 맥북에서 설치 (Apple Silicon)

### 1-1. 터미널 열기

1. `command + space` 를 눌러 Spotlight 를 엽니다.
2. `터미널` (Terminal) 을 입력하고 `return` 을 누릅니다.

### 1-2. 지금 버전 확인

터미널에 아래 세 줄을 한 줄씩 붙여 넣고 `return` 을 누릅니다.

```
uname -m
python3 --version
python3 -c "import mujoco; print(mujoco.__version__)"
```

- 첫 줄이 `arm64` 이면 Apple Silicon 입니다.
- 둘째 줄이 `Python 3.11.x` 또는 `Python 3.12.x` 면 1-4 로 갑니다. `3.9.x` 처럼 더 낮거나 `command not found` 가 나오면 1-3 을 합니다.
- 셋째 줄이 `ModuleNotFoundError` 면 MuJoCo 가 없는 것입니다. 1-5 에서 설치되니 그대로 둡니다.

### 1-3. Python 3.12 설치 (필요할 때만)

1. 브라우저에서 python.org 의 다운로드(Downloads) → macOS 로 갑니다.
2. Python 3.12 의 "macOS 64-bit universal2 installer" 를 받습니다.
3. 받은 `.pkg` 파일을 더블클릭하고 계속(Continue) → 동의(Agree) → 설치(Install) 를 누릅니다.
4. 터미널을 새로 열고 `python3.12 --version` 을 입력해 `Python 3.12.x` 가 나오는지 확인합니다.

### 1-4. 코드 풀기

받은 `incline_env.zip` 이 다운로드(Downloads) 폴더에 있다고 가정합니다.

```
mkdir -p ~/dev
cd ~/dev
unzip ~/Downloads/incline_env.zip
cd incline_env
```

### 1-5. 가상환경과 패키지

```
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -c "import mujoco, sys; print('mujoco', mujoco.__version__, '/ python', sys.version.split()[0])"
```

마지막 줄이 `mujoco 4.0.1 / python 3.12.x` 처럼 나오면 됩니다. MuJoCo 4.0.1 은 Python 3.11 이상이 필요하고(3.10 지원 종료), Intel Mac 용 설치 파일이 없습니다(Apple Silicon Mac, Windows, Linux 만).

`pip install "mujoco[usd]"` 처럼 `[usd]` 를 붙여 설치하지 마세요. USD 파일 변환에만 필요한 확장인데, Linux 화면 없는 서버(osmesa)에서는 `import mujoco` 하자마자 멈춥니다(2026-12-01 확인). USD 변환이 필요하면 가상환경을 따로 만들어 거기에만 설치합니다. 검사 실행기는 설치된 MuJoCo 가 `common/config.yaml` 의 `mujoco_version` 과 다르면 멈춥니다. (1-2 에서 python3 가 이미 3.11 이나 3.12 였다면 `python3.12` 대신 `python3` 를 써도 됩니다.)

터미널을 새로 열 때마다 `cd ~/dev/incline_env` 와 `source .venv/bin/activate` 를 먼저 합니다.

## 2. 실행

모든 검사는 `run_test.py <검사 이름>` 으로 돌립니다. 빗면은 예전처럼 `run_incline.py` 도 됩니다.

```
python assets/samples/make_samples.py                         # 샘플 에셋 10종 만들기 (처음 한 번)
python run_test.py settle assets/samples/*.xml                # 가만히 두기
python run_test.py drop   assets/samples/*.xml                # 떨어뜨리기
python run_test.py spin   assets/samples/*.xml                # 스핀 (축 3개 x seed 10 이라 10분 안팎)
python run_test.py pick   assets/samples/*.xml                # 집어 옮기기 (그리퍼 2종 x seed 10)
python run_test.py probe  assets/*/model.xml                  # 홈 검사 (decomposed, single_hull x seed 10)
python run_test.py drop my_asset.xml --seeds 3 --no-video     # 내 에셋 빠르게 확인
```

LIBERO 에셋은 `tools/convert_libero.py` 로 변환한 `*_sim.xml` 을 넣습니다 (변환본은 저장소에 올리지 않음).

버킷 구조(`assets/libero_{name}/{name}.xml`)의 LIBERO 는 `libero_` 를 붙인 이름을 줍니다. 이슈 #6 규칙대로 `<출력 폴더>/libero_{name}_sim/` 에 `{name}_sim.xml` 과 `provenance.json`(원본 asset_id·해시, 바꾼 내용)을 만듭니다.

```
python tools/convert_libero.py <버킷 assets 폴더> <출력 폴더> libero_ketchup libero_basket ...
```

Palatial MuJoCo export(`articulation/mjcf/model.xml`)는 `tools/convert_palatial.py` 로 검사용 파일을 만듭니다 (변환본은 저장소에 올리지 않음).

```
python tools/convert_palatial.py <압축 푼 에셋 폴더> palatial_d00054-bowl-593240
```

- 부품이 여러 개면 export 의 상대 위치 그대로 강체 하나로 합칩니다 (뚜껑, 받침 등 포함).
- 모든 부품에 `<inertial>` 이 있으면 평행축 정리로 합친 값을 쓰고 `<asset_id>.xml` 로 저장합니다.
- `<inertial>` 이 없으면 충돌 geom 만으로 MuJoCo 가 계산한 값(밀도 1000 kg/m³)을 쓰고 `<asset_id>_sim.xml` 로 저장합니다.
- `--mass json` 을 붙이면 같은 계산 뒤 질량과 관성을 같은 비율로 맞춰 총질량을 `physics_*.json` 의 `total_mass`(Palatial 추정값)로 하고 `<asset_id>_sim_json.xml` 로 저장합니다. 무게중심, 주축 방향, 관성 비율은 그대로입니다. `<inertial>` 이 있는 원본도 이 추정 질량을 쓰므로 같은 기준이 됩니다.
- **팀 기준은 기본값(`--mass density`, 밀도 1000)입니다 (2026-12-08 팀 결정).** `physics_*.json` 의 `total_mass` 는 AI 추정값이라 쓰지 않습니다. #33 의 json 추정 질량 결정을 바꾼 것입니다. 버킷 `assets/` 의 `mjcf_path` 도 `_sim.xml` 입니다. `--mass json` 은 비교용으로만 남겨 둡니다.
- 텍스처는 빼고 색만 남깁니다. 별도 충돌 메시가 없는 SimReady 에셋은 시각 메시가 그대로 충돌 형상(볼록 껍질)이 됩니다.
- Palatial MJCF 에는 friction 이 없어 MuJoCo 기본값 1.0 이 적용됩니다. 물성 json 의 마찰 추정값은 옮기지 않습니다.

결과 페이지: `results/<검사>/index.html` 을 브라우저로 엽니다.

빗면만 따로 돌릴 때:

```
python assets/samples/make_samples.py                     # 샘플 에셋 7종 만들기 (처음 한 번)
python run_incline.py assets/samples/*.xml                # 샘플 7종 x seed 10, 영상은 seed 0 만
python run_incline.py my_asset.xml --seeds 3 --no-video   # 내 에셋 빠르게 확인
python run_incline.py my_asset.xml --material glass       # materials.yaml 값으로 접촉값 덮어쓰기
```

영상 만들기에서 OpenGL 오류가 나면 `--no-video` 로 먼저 수치만 확인하세요. (macOS 영상 렌더링은 아직 실제로 확인하지 못했습니다.)

### 집어 옮기기 검사에 측면 영상 추가하기

집게가 닫힐 때 손가락과 물체가 닿는 부분을 옆에서 보려면 `simasset_env` 폴더에서 다음처럼 실행합니다. 기존 영상을 돌려 보는 기능은 없으므로 검사할 때 옵션을 지정합니다.

```bash
python run_test.py pick assets/samples/block_mu05.xml --seeds 1 --out results-check --pick-side-out side-check
```

- 두 폴더 모두 아직 없는 이름을 쓰고, 한쪽을 다른 폴더 안에 두지 마세요. 영상이 기록되는 시드에만 측면 카메라를 추가합니다. 옵션을 생략하면 기존 방식대로 실행합니다.
- `results-check`에는 표준 결과를, `side-check`에는 같은 하위 경로로 `clip_side.mp4`와 `manifest.json`을 저장합니다. 예를 들어 RG6는 `side-check/pick/block_mu05/file_rg6_160_seed0/`에서 확인합니다. 측면 폴더는 표준 결과 등록 대상에서 제외하세요.
- 측면 영상은 물체 중심을 따라가며 집게 위치에 맞춰 거리를 조정합니다. 들린 높이는 시계열로 확인합니다. 녹화 중에는 렌더링 시간과 디스크 사용량이 늘어납니다.

같은 컴퓨터에서 옵션을 끈 결과와 비교하려면 아래 명령을 실행합니다. 검사 도구는 `ffprobe`가 필요합니다. 표준 CSV 3개와 영상 2개가 같은지, 명세에 기록한 파일 해시와 측면 영상의 프레임별 재생 시각이 맞는지 검사합니다.

```bash
python run_test.py pick assets/samples/block_mu05.xml --seeds 1 --out control-check
python tools/check_pick_side.py control-check results-check side-check
```

## 3. 결과 보기

`results/incline/index.html` 은 서버 없이 브라우저로 여는 파일입니다.

- 터미널: `open results/incline/index.html`
- 또는 Finder 에서 `dev` → `incline_env` → `results` → `incline` → `index.html` 더블클릭

에셋별 표, 개요 그래프, 실행별 그래프와 영상이 한 페이지에 나옵니다. 영상과 그래프는 같은 폴더 안 파일을 상대 경로로 불러오므로 `results` 폴더 구조를 그대로 두고 여세요.

창에서 직접 움직임을 보려면:

```
mjpython view_incline.py assets/samples/block_mu03.xml      # macOS 는 python 대신 mjpython
```

## 4. 빗면 검사가 하는 일 (방식 B: 고정 각도에서 가속도 재기)

| 단계 | 내용 |
| --- | --- |
| 1. 평평한 바닥에서 안착 | 빗면에서 먼 바닥(x=3 m)에 놓고 에셋이 스스로 고르는 자세(rest pose)를 얻습니다 |
| 2. 예측 | 파일의 μ 와 질량중심, 1단계 받침점으로 운동 모드(sliding / toppling / rolling / static)와 가속도 `a = g(sinθ − μcosθ)` 를 예측합니다 |
| 3. 빗면에 놓기 | 그 자세를 45° 돌려 빗면 위쪽 끝 근처, 표면 2 mm 위에 놓습니다. seed 마다 기울기 ±2°, 위치 ±1 mm 를 흔듭니다 |
| 4. 빗면 구간 | 빗면 방향 속도에 직선을 맞춰 가속도를 구하고 `μ_k = (g sinθ − a)/(g cosθ)` 로 역산합니다 |
| 5. 바닥 구간 | 빗면을 내려온 뒤 바닥(z=0)에서 멈출 때까지 기록하고, 빗면 아래 끝(x=0)에서 멈춘 곳까지 거리(run-out)를 잽니다 |

장면: 바닥 plane (z=0) 은 공통 scene.xml 그대로이고, 빗면은 이 검사만 쓰는 고정 box 입니다 (길이 0.4 m, 폭 0.3 m, 두께 2 cm, 45°). 빗면 아래 끝이 원점에서 바닥과 만나고 내리막은 +x 방향입니다.

## 5. 빗면 주요 지표 (summary.csv)

| metric | 단위 | 뜻 |
| --- | --- | --- |
| `mode_pred` / `motion_mode` | | 빗면 위 예측 / 관측 운동 모드 |
| `mode_match` | 0/1 | 일치 여부 |
| `mu_k_eff`, `mu_k_err_pct` | , % | (sliding 일 때) 역산한 μ_k, 파일 μ 대비 오차 |
| `accel_err_pct` | % | 예측 가속도 대비 오차 |
| `max_lift_mm` | mm | 미끄러지는 동안 빗면 법선 방향으로 뜬 최대 높이 |
| `max_tilt_on_ramp_deg` | deg | 빗면 위 최대 기울어짐 |
| `ramp_exit_speed_mm_s` | mm/s | 바닥에 닿기 직전 속도 |
| `landing_speed_loss_pct` | % | 빗면 끝 모서리에서 바닥에 부딪히며 잃은 속도 |
| `runout_mm` | mm | 빗면 아래 끝(x=0)에서 멈춘 질량중심까지 수평 거리 |
| `lateral_drift_mm` | mm | 옆(y)으로 샌 거리 |
| `settle_time_s` | s | 정지 판정 시각 |
| `peak_pen` | mm | 실행 중 최대 관통 깊이 (참고값) |
| `rest_pen` | mm | 정지 판정 후 0.5 s 평균 관통 깊이 (참고값) |
| `energy_increase_pct` | % | 놓은 순간 대비 에너지 최대 증가. 5% 를 넘으면 `diverged` |

`status`: `ok`, `unsettled` (8 s 안에 안 멈춤, 예: 굴러가는 구), `diverged`, `missing_inertial`, `error`

결과 폴더는 `results/incline/{asset_id}/{material}_base_seed{n}/` 이고, 실행마다 `summary.csv`, `timeseries.csv`(공통 16열), `timeseries_incline.csv`(빗면 전용 열), `meta.json`, `plot.png`, 영상 2벌(seed 0)이 들어갑니다. mm 지표는 `_pct_diag`(바운딩박스 대각선 대비 %) 값이 함께 기록됩니다.

## 6. 에셋 파일 형식 (현재 가정)

- MJCF(.xml) 하나. `worldbody` 아래 첫 body 가 에셋입니다.
- 모든 body 에 `<inertial>` 이 있어야 합니다. 없으면 실행하지 않고 `missing_inertial` 로 기록합니다.
- `contype="0" conaffinity="0"` geom 은 visual(group 1), 나머지는 collision(group 3, priority 1) 으로 처리합니다.
- 충돌 메시는 미리 볼록 분해한 조각들을 넣습니다 (공통규약 4장).
- 파일에 적힌 solref, solimp 는 쓰지 않습니다. 모든 에셋에 공통값 solref (0.01, 1.0), solimp (0.99, 0.999, 0.001) 을 덮어쓰고, 원래 값은 meta.json 에 남깁니다. friction 은 파일 값을 씁니다.

## 7. settle, drop, spin

**가만히 두기 (settle)** `tests/settle.py`

- 최저점이 바닥 1 mm 위가 되게 똑바로 놓고 8 s 고정으로 둡니다. 안착해도 끝까지 돌립니다.
- 주요 지표: `jitter`, `drift` (7~8 s), `jitter_prev` (6~7 s), `amplitude`, `settle_class` (still / settling_late / moving / contact_jitter / wobble), `settle_time_s`, `rest_pen`
- 계산식은 `common/jitter_metric.py` 맨 위 설명에 있습니다.

**떨어뜨리기 (drop)** `tests/drop.py`

- 최저점이 바닥 1 m 위가 되게 놓고 떨어뜨립니다. condition 은 `base`(똑바로 선 자세)와 `tilt30`(30° 기울인 자세) 두 가지입니다. 안착 판정 1.5 s 뒤 끝냅니다(최소 기록 시간 없음, 상한 8 s).
- 주요 지표: `peak_pen`, `rest_pen`, `slide_mm`, `settle_time_s` (첫 접촉부터), `bounce_height_mm`, `n_impacts`, `tilt_final_deg`, `toppled` (20° 초과)

**스핀 (spin)** `tests/spin.py`

- 중력 0, 바닥 1 m 위. 형상(충돌 geom, 균일 밀도)으로 구한 주축 3개를 각각 condition 으로 돌립니다: `geom_axis_min`, `geom_axis_mid`, `geom_axis_max`. 2 회전/s.
- 주요 지표: `axis_dev_max_deg`, `axis_dev_final_deg`, `expected_stable`
- 읽는 법: 파일의 관성이 형상과 맞으면 min, max 축 회전은 몇 도 안에서 유지되고, mid 축은 정상 에셋도 뒤집힙니다 (중간축 정리). `expected_stable=1` 인데 축 이탈이 크면 파일의 관성이 형상과 어긋난 것입니다. `expected_stable=undefined` 는 관성이 같은 축이 둘이라 비교할 수 없는 경우입니다.
- 참고값 `decl_vs_geom_axis_deg`, `inertia_ratio`, `com_offset_mm` 은 원인 설명용 입력값입니다. 판정에 쓰지 않습니다.
- 에셋 body 가 2개 이상이면 `not_applicable` 입니다.

새 샘플: `sphere_offcom` (질량 중심 1 cm 어긋난 구), `block_rotinertia` (관성 주축을 30° 돌려 적은 블록), `block_swapinertia` (Ixx, Iyy 를 바꿔 적은 블록)

## 8. 폴더

```
common/   scene.xml config.yaml materials.yaml config.py load_asset.py settle.py metrics.py
          jitter_metric.py recorder.py writer.py
tests/    _base.py (settle·drop·spin 공통 도우미) settle.py drop.py spin.py incline.py incline_plot.py
assets/samples/   make_samples.py 와 샘플 10종
run_test.py       실행기 (모든 검사)
run_incline.py    빗면 실행기 (예전 방식)
report.py         결과 모음 (index.html, overview.png, all_summary.csv)
view_incline.py   창으로 보기
```
