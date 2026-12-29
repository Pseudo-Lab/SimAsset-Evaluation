# 관절체·연체 에셋 검사 (isaac_env_extra)

작성: 2026-12-28 (KST), 홍주영 + Claude / 상태: 초안

기존 `isaac_env`는 강체 하나짜리 에셋만 돌립니다. 이 폴더는 관절체와 연체를 맡습니다. 두 실행기는 조건(`conditions.yaml`), 카메라와 영상 인코더를 공유합니다.

| 종류 | 예 | 돌리는 곳 |
| --- | --- | --- |
| 강체 하나 | 병, 저울 | `isaac_env` |
| 부품 여러 개 (`parts`) | 서랍, 문, 손잡이 달린 양동이, 뚜껑 있는 통, 토막을 이어 만든 호스·케이블 | 여기. CPU로 미리 볼 수 있음 |
| 연체 (`surface` 천, `volume` 스펀지) | 천, 스펀지 | 여기. GPU 필수 |

## 확인한 것과 안 한 것

| 항목 | 상태 |
| --- | --- |
| 관절체 물리 | 확인. CPU용 PhysX(ovphysx 0.8.1)로 시험 에셋 10종과 TRINIX 에셋 12개를 돌림 |
| 관절체를 Isaac Sim에서 | L4에서 생성 샘플 서랍과 체인 7건을 실행했습니다. |
| 연체 물리 | L4에서 생성 샘플 천과 스펀지 6건을 실행했습니다. 스펀지 3건은 미정지입니다. 물리 단계별 속도 기록은 이후 추가해 로컬에서만 점검했습니다. |
| 연체 측정 코드 | 확인. MuJoCo의 연체 계산 결과를 넣어 봄. 10배 단단하게 하면 눌림이 37%에서 3%로 줄어듦 |
| 실제 TRINIX 파일 | 관절체·여러 부품 7개는 CPU로 돌림. 천·스펀지는 파일 점검만 함 |
| Palatial·NVIDIA의 여러 부품 에셋 8개 | CPU로 돌림 |
| 빗면·본체 회전 | TRINIX 여러 부품 5개를 CPU로 16건 돌림. Isaac Sim(GPU)에서는 안 돌림 |

## 쓰는 법

실행 목록은 두 개입니다. 경로는 `--assets-root` 기준입니다. 팀이 만든 에셋은 디스코드 에셋제작 채널의 `SimAsset_final.zip`을 푼 폴더, 나머지는 MinIO 버킷 기준입니다. 이름이 `_before`로 끝나는 3개는 고치기 전 파일이고 `SimAsset_1222-2`, `SimAsset_1224` 폴더에 있습니다.

| 목록 | 내용 | 실행 |
| --- | --- | --- |
| `assets_extra.csv` | 관절체·여러 부품 15개, 천·스펀지 2개, 고치기 전 파일 3개(`_before`) | 이 폴더의 `run_extra.py`, `run.sh` |
| `assets_trinix.csv` | TRINIX 강체 하나짜리 5개 | 기존 `isaac_env`에 `--assets-csv`로 지정 |

새 목록은 `assets_extra.example.csv`를 복사해 만듭니다. `spin_body`에는 회전시킬 본체 부품 이름을 적습니다. 비워 두면 회전 검사를 건너뜁니다.

```bash
# 1) 파일 점검. 물리 없이 몇 초
pip install usd-core numpy pyyaml
python3 isaac_env_extra/run_extra.py --assets-csv assets_extra.csv --assets-root ~/assets --inspect

# 2) 관절체를 CPU로 미리 돌리기 (리눅스·윈도우. Mac용 패키지는 없음)
pip install ovphysx==0.8.1.45833638316 physx-usd-schemas newton-usd-schemas
python3 isaac_env_extra/run_extra.py --assets-csv assets_extra.csv --assets-root ~/assets --engine cpu --out ~/extra_cpu

# 3) Isaac Sim (GPU 인스턴스)
ACCEPT_EULA=Y bash isaac_env_extra/run.sh --assets-root ~/assets --assets-csv assets_extra.csv --out ~/results_extra
```

빗면과 회전만 돌리려면 `--tests`와 `--assets`를 붙입니다. TRINIX 여러 부품 5개는 빗면 10건, 회전 6건입니다.

```bash
ACCEPT_EULA=Y bash isaac_env_extra/run.sh --assets-root ~/assets --assets-csv assets_extra.csv --out ~/results_extra_incline_spin \
  --tests incline,spin --assets trinix_n00588,trinix_d00192,trinix_d00904,trinix_rubber_hose,trinix_usbc_cable
```

GPU에서는 답을 아는 시험 에셋을 먼저 돌립니다.

```bash
python3 isaac_env_extra/samples.py ~/extra_samples
ACCEPT_EULA=Y bash isaac_env_extra/run.sh --assets-root ~/extra_samples --assets-csv ~/extra_samples/assets_extra.csv --out ~/results_samples
```

| 시험 에셋 | 나와야 하는 값 (CPU에서 확인) |
| --- | --- |
| `drawer` | `rail_low` 끝 위치 −200 mm, `rail_low_contact`도 −200 mm |
| `drawer_blocked` | `rail_low`는 −200 mm, `rail_low_contact`는 −60 mm에서 걸림 |
| `bucket` | `hinge_low` −90도, `hinge_high` 90도 |
| `jar` | 낙하 뒤 뚜껑이 몸통에서 100 mm 넘게 벗어남 |
| `drawer_open` | `start_jump_mm` 0.5 미만 (50이면 서랍이 첫 순간에 닫힌 것) |
| `bucket_stiff` | `hinge_high` 90도 |
| `jar_sunk` | `start_jump_mm` 0.3 초과 (뚜껑이 박힌 채 시작) |
| `chain` | 오류 없이 끝남 |
| `tray` | 회전 두 축 모두 `axis_dev_max_deg` 15도 미만 |
| `tray_swapped` | `geom_axis_min` 90도 초과, `geom_axis_max` 15도 미만 |
| `cloth`, `sponge` | 기준값 없음. 오류 없이 끝나고 바닥에 멈추는지 확인 |

## 검사

- `settle`, `drop`: 놓는 높이와 기울기는 `conditions.yaml`과 같습니다. 시드 기본값은 0입니다.
- `joint`: 밑판을 고정하고 중력을 끈 채 관절을 하나씩 양 끝까지 밀어 봅니다. 같은 동작을 두 번 합니다.
  - 파일 설정 그대로. PhysX는 관절로 이어진 부품끼리 충돌을 기본으로 끄기 때문에, 앞이 막힌 서랍도 뚫고 나옵니다.
  - 관절 마찰은 0으로 둡니다. 마찰이 미는 힘보다 크면 범위를 볼 수 없기 때문입니다. `settle`, `drop`에서는 파일 값을 씁니다.
  - `_contact`: 그 충돌을 켭니다. 여기서만 덜 움직이면 부품끼리 걸린다는 뜻입니다.

- `incline`: 45도 빗면에 에셋 전체를 놓습니다. `base`는 0도, `yaw90`은 빗면 위에서 90도 돌린 방향입니다. 연체는 돌리지 않습니다.
- `spin`: `spin_body`에 적은 본체 하나만 남기고 나머지 부품과 관절을 끕니다. 무중력에서 초당 2바퀴로 8초 돌립니다. 최소축(`geom_axis_min`)과 최대축(`geom_axis_max`) 2건입니다.
  - 양동이는 `Bucket`, 쿠키 용기는 `Jar_Body`, 채소 그릇은 `Bowl`입니다. 토막을 이은 호스와 케이블은 본체가 없어 "해당 없음"으로 건너뜁니다.
  - 부품을 다 함께 돌리면 얹힌 부품이 날아가서 관성 값을 볼 수 없습니다.

세상에 고정된 채 내보낸 에셋은 고정을 풀고 떨어뜨립니다. 푼 관절 이름은 `result.json`의 `released_world_joints`에 남습니다. 그래서 벽에 고정해야 하는 문은 넘어집니다. 문은 `joint` 결과만 보세요.

관절이 열린 채 저장된 파일은 그 위치를 엔진에 알려 줍니다(`joint_state_added`). 안 그러면 PhysX가 첫 순간에 0 위치로 옮깁니다.

## 결과

`<out>/<검사>/<에셋>/<조건>_seed<번호>/`

| 파일 | 내용 |
| --- | --- |
| `result.json` | 상태와 측정값 |
| `poses.npz` / `nodes.npz` | 부품 자세 / 연체 절점 위치 |
| `replay.usdc` | 움직임 재생 파일. USD를 여는 프로그램에서 볼 수 있음 (Blender에서는 안 열어 봄, 질감은 빠질 수 있음) |
| `clip_visual.mp4` | 영상. Isaac에서 시드 0만 |

### 영상이 없을 때

물리 계산을 마치면 `result.json`에 측정값과 검사 상태(`status`)를 먼저 저장합니다. 영상 상태(`video_status`)는 별도로 확인합니다.

- `not_requested`는 촬영을 요청하지 않은 경우입니다. `pending`이 남으면 로그에서 중단 여부를 확인합니다.
- `bake_failed`나 `render_failed`이면 해당 실행의 `video_error.txt`와 로그를 확인합니다. 나머지 검사를 계속하고 마지막에 오류를 반환합니다.
- `frames_ready`는 PNG 촬영 완료를 뜻합니다. 인코딩에 실패했다면 FPS와 파일 번호, 개수를 확인하고 저장소 루트에서 `bash isaac_env/encode_videos.sh <결과_폴더>`로 재시도합니다. 기존 MP4는 보존합니다. 기본값은 60 fps입니다.

연체는 `soft_steps.csv`에 물리 단계별 속도와 기준 미만 유지 시간를 남깁니다. 영상 프레임 사이에 발생한 움직임도 확인할 수 있습니다.

전체 표는 `<out>/summary_*.csv`입니다.

| 측정값 | 뜻 |
| --- | --- |
| `start_jump_mm`, `start_jump_part` | 첫 순간에 가장 많이 튄 부품과 거리. 정상은 약 0.02 mm. 크면 부품끼리 겹친 채 시작한 것 |
| `miss`, `miss_pct` | 관절을 끝까지 밀었을 때 못 미친 거리와 비율 |
| `over_limit` | 관절이 한계를 넘어간 양 (도 또는 mm) |
| `max_gap_mm`, `max_twist_deg` | 이어져 있어야 할 두 부품이 벌어지거나 틀어진 정도 |
| `root_slide_mm`, `root_max_tilt_on_ramp_deg` | 빗면에서 밑판이 내려간 거리와 가장 많이 기운 각도. 바닥에 닿기 전까지만 잼 |
| `root_reached_floor`, `floor_time_s` | 밑판이 바닥까지 내려왔는지와 그 시각 |
| `max_ramp_penetration_mm` | 밑판이 빗면을 파고든 깊이 |
| `axis_dev_max_deg`, `axis_dev_final_deg` | 회전축이 처음 방향에서 벗어난 최대 각도와 마지막 각도 |
| `expected_stable` | 안정해야 하는 축이면 1. 두 축의 관성이 2% 안으로 비슷하면 `undefined`이고 판정에 쓰지 않음 |
| `inertia_ratio`, `com_offset_mm` | 파일에 적힌 관성과 무게중심이 충돌 형상으로 계산한 값과 얼마나 다른지. 관성은 1이면 같음 |
| `inertia_authored` | 파일에 관성이 적혀 있는지. `False`면 엔진이 형상으로 계산하므로 회전 검사를 통과해도 파일이 맞다는 근거가 아님 |
| `loose_part_shift_mm` | 관절 없이 얹힌 부품이 밑판에서 벗어난 거리 |
| `max_stretch_p99_pct` | 연체가 늘어난 정도. 모서리의 99%가 이 값 이하 |
| `final_volume_change_pct` | 스펀지류의 부피 변화 |
| `max_inverted_elements` | 뒤집힌 요소 수. 0이 아니면 계산이 깨진 것 |

통과·불통과는 판정하지 않습니다. 관절체와 연체의 기준값이 아직 없습니다.

## 한계

- **팀 DB에 등록되지 않습니다.** 검토 화면이 강체 검사 형식만 받습니다. 영상과 표로 봅니다.
- 강체 결과와 숫자를 바로 비교하지 않습니다. 관절체는 CPU 물리, 연체는 GPU 물리로 계산합니다.
- 연체 물성값은 `assets_extra.csv`에 적은 값이 그대로 결과를 좌우합니다. 근거를 `note`에 남겨 주세요.
- `volume`은 닫힌 메시만 됩니다. 구멍이 있으면 멈추고 알려 줍니다.
- 길이 단위가 m가 아닌 관절체는 멈춥니다. m로 다시 내보내 주세요. 연체는 자동으로 바꿉니다.
- 회전 검사는 본체만 봅니다. 뚜껑, 받침, 손잡이, 채소의 관성은 확인하지 않습니다.
- 호스와 케이블은 빗면에서 말리거나 굴러가 끝까지 안 멈출 수 있습니다. 기준값이 없어 참고용입니다.
- 위치만 묶인 관절(호스·케이블)은 꺾인 각도와 벌어짐만 잽니다. 그 밖의 축이 둘 이상인 관절은 측정하지 않습니다.
- 충돌 형상이 없는 부품은 무게중심도 틀릴 수 있습니다. 파일 점검에서 알려 줍니다.

## 자체 시험

```bash
python3 -m unittest discover -s isaac_env_extra
```
