# 관절체·연체 에셋 검사 (isaac_env_extra)

작성: 2026-12-28 (KST), 홍주영 + Claude / 상태: 초안

기존 `isaac_env`는 강체 하나짜리 에셋만 돌립니다. 이 폴더는 나머지를 맡습니다. `isaac_env`의 파일은 고치지 않았고, 조건(`conditions.yaml`)과 카메라 코드만 읽어 씁니다.

| 종류 | 예 | 돌리는 곳 |
| --- | --- | --- |
| 강체 하나 | 병, 저울 | `isaac_env` |
| 부품 여러 개 (`parts`) | 서랍, 문, 손잡이 달린 양동이, 뚜껑 있는 통, 토막을 이어 만든 호스·케이블 | 여기. CPU로 미리 볼 수 있음 |
| 연체 (`surface` 천, `volume` 스펀지) | 천, 스펀지 | 여기. GPU 필수 |

## 확인한 것과 안 한 것

| 항목 | 상태 |
| --- | --- |
| 관절체 물리 | 확인. CPU용 PhysX(ovphysx 0.8.1)로 시험 에셋 10종과 TRINIX 에셋 12개를 돌림 |
| 관절체를 Isaac Sim에서 | **안 해봄** |
| 연체 물리 | **안 해봄.** PhysX가 연체는 GPU에서만 계산함 |
| 연체 측정 코드 | 확인. MuJoCo의 연체 계산 결과를 넣어 봄. 10배 단단하게 하면 눌림이 37%에서 3%로 줄어듦 |
| 실제 TRINIX 파일 | 관절체·여러 부품 7개는 CPU로 돌림. 천·스펀지는 파일 점검만 함 |
| Palatial·NVIDIA의 여러 부품 에셋 8개 | CPU로 돌림 |

## 쓰는 법

실행 목록은 두 개입니다. 경로는 `--assets-root` 기준입니다. 팀이 만든 에셋은 디스코드 에셋제작 채널의 `SimAsset_final.zip`을 푼 폴더, 나머지는 MinIO 버킷 기준입니다. 이름이 `_before`로 끝나는 3개는 고치기 전 파일이고 `SimAsset_1222-2`, `SimAsset_1224` 폴더에 있습니다.

| 목록 | 내용 | 실행 |
| --- | --- | --- |
| `assets_extra.csv` | 관절체·여러 부품 15개, 천·스펀지 2개, 고치기 전 파일 3개(`_before`) | 이 폴더의 `run_extra.py`, `run.sh` |
| `assets_trinix.csv` | TRINIX 강체 하나짜리 5개 | 기존 `isaac_env`에 `--assets-csv`로 지정 |

새 목록은 `assets_extra.example.csv`를 복사해 만듭니다.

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
| `cloth`, `sponge` | 기준값 없음. 오류 없이 끝나고 바닥에 멈추는지 확인 |

## 검사

- `settle`, `drop`: 놓는 높이와 기울기는 `conditions.yaml`과 같습니다. 시드 기본값은 0입니다.
- `joint`: 밑판을 고정하고 중력을 끈 채 관절을 하나씩 양 끝까지 밀어 봅니다. 같은 동작을 두 번 합니다.
  - 파일 설정 그대로. PhysX는 관절로 이어진 부품끼리 충돌을 기본으로 끄기 때문에, 앞이 막힌 서랍도 뚫고 나옵니다.
  - 관절 마찰은 0으로 둡니다. 마찰이 미는 힘보다 크면 범위를 볼 수 없기 때문입니다. `settle`, `drop`에서는 파일 값을 씁니다.
  - `_contact`: 그 충돌을 켭니다. 여기서만 덜 움직이면 부품끼리 걸린다는 뜻입니다.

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

전체 표는 `<out>/summary_*.csv`입니다.

| 측정값 | 뜻 |
| --- | --- |
| `start_jump_mm`, `start_jump_part` | 첫 순간에 가장 많이 튄 부품과 거리. 정상은 약 0.02 mm. 크면 부품끼리 겹친 채 시작한 것 |
| `miss`, `miss_pct` | 관절을 끝까지 밀었을 때 못 미친 거리와 비율 |
| `over_limit` | 관절이 한계를 넘어간 양 (도 또는 mm) |
| `max_gap_mm`, `max_twist_deg` | 이어져 있어야 할 두 부품이 벌어지거나 틀어진 정도 |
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
- 빗면 검사는 없습니다.
- 위치만 묶인 관절(호스·케이블)은 꺾인 각도와 벌어짐만 잽니다. 그 밖의 축이 둘 이상인 관절은 측정하지 않습니다.
- 충돌 형상이 없는 부품은 무게중심도 틀릴 수 있습니다. 파일 점검에서 알려 줍니다.

## 자체 시험

```bash
cd isaac_env_extra && python3 -m unittest test_extra
```
