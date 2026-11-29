# 에셋 변환 도구

NVIDIA SimReady USD 에셋을 검사에서 바로 불러올 수 있는 MuJoCo 3.17 MJCF로 변환합니다. 결과물은 [검사환경 공통규약 v4](../docs/검사환경-공통규약-전체본_v4.md) 4장 "에셋 불러오기"를 따르고, 공유하기 전에 확인해야 할 항목을 변환할 때 함께 점검합니다.

## 왜 변환이 필요한가

- 검사는 `mujoco==3.17.0`에서 MJCF를 불러옵니다. MuJoCo가 USD를 직접 읽는 기능은 4.x부터 실험적으로 제공되며, 규약은 버전을 고정합니다(2장).
- SimReady 패키지의 MuJoCo용 변형은 충돌 형상을 볼록껍질 하나(`convexHull`)로 지정합니다. 열린 상자나 깡통은 속이 막힌 덩어리처럼 충돌합니다.
- 같은 패키지의 PhysX용 변형은 오목한 메시를 그대로 쓰는 `sdf`를 지정합니다. 원래 의도한 충돌 형상은 이쪽입니다. MuJoCo는 메시마다 볼록껍질로 충돌하므로, 이 형상을 볼록 조각 여러 개로 나눠 근사합니다(규약 4장 "미리 Convex decomposition한 결과를 넣습니다").

## 실행

`asset_conversion/`에서 실행합니다. Python 3.11과 `uv`가 필요합니다.

```bash
uv sync --locked --python 3.11 --extra test
# 이미지를 빼고 받습니다. 리비전은 공유한 목록에 적힌 값으로 고정합니다.
uv run simasset-convert fetch box_cardboard_open_a01 container_can_tin_open_a01 \
  --revision 7879e0e50423290300ac20ecd6e727325f680b60 --dest /path/to/simready
uv run simasset-convert simready /path/to/simready/box_cardboard_open_a01 /path/to/simready/container_can_tin_open_a01 \
  --out /path/to/converted --revision 7879e0e50423290300ac20ecd6e727325f680b60
uv run pytest -q
```

에셋마다 `<out>/<에셋>/` 아래에 `<에셋>.xml`, `meshes/`, `meta.json`이 생깁니다. 한 줄씩 출력되는 결과에서 `ok`가 `true`가 아니면 그 에셋은 공유하지 않고 `checks`를 확인합니다. 하나라도 실패하면 종료 코드는 `2`입니다.

## 결과물

| 규약 4장 | 변환 결과 |
| --- | --- |
| 질량과 관성은 파일 값을 그대로 씀 | `<inertial>`에 USD 값을 그대로 넣고 `inertiafromgeom="false"`로 둡니다. 다시 계산하지 않습니다 |
| 질량이 없으면 `missing_inertial` | 지어내지 않고 `meta.json`에 기록합니다. MJCF는 만들지만 공유 대상이 아닙니다 |
| 미리 볼록 분해, 도구·버전·파라미터·seed·조각 수·OS 기록 | CoACD로 분해하고 모든 값을 `meta.json`의 `decomposition`, `environment`에 남깁니다 |
| Z-up, m·kg | 스테이지 단위와 위쪽 축을 변환합니다 |
| visual과 collision을 다른 group으로 | collision 조각은 group 3, 화면용 메시는 group 1(충돌 없음)입니다 |
| 접촉값은 불러올 때 공통값으로 덮어씀 | 에셋 파일에는 USD 물리 재질의 동마찰 계수만 넣고 `solref`·`solimp`·`priority`는 넣지 않습니다 |

## 변환할 때 점검하는 것

| 점검 | 이유 |
| --- | --- |
| MuJoCo 3.17.0에서 MJCF를 그대로 불러옴 | 검사 버전에서 열리지 않으면 쓸 수 없습니다 |
| 불러온 질량·관성이 USD 값과 같음 | 규약 4장의 "파일 값 그대로" |
| 질량중심이 충돌 형상 안에 있음 | 좌표 변환 실수를 잡습니다. 아래 참고 |
| 불러온 충돌 조각 수가 분해 결과와 같음 | 빠지거나 거부된 조각이 없는지 확인합니다 |

### 질량 정보를 읽는 규칙

- USD Physics에서는 강체(`RigidBodyAPI`)에 적힌 질량 정보가 충돌 메시에 적힌 값보다 우선합니다. SimReady 패키지에는 두 곳 모두 값이 있고 서로 다른 경우가 있습니다. 예를 들어 `handTool_pry_bar_hook_a01`은 질량중심이 2.3 cm 다릅니다.
- 질량중심과 관성 주축은 그 값이 적힌 prim의 좌표계 기준입니다. 충돌 메시와 같은 변환으로 몸체 좌표계에 옮겨야 합니다. 회전이 걸린 prim에서 이를 빠뜨리면, 예를 들어 `container_can_tin_open_a01`의 질량중심이 몸체 밖(z = -82 mm)에 놓여 낙하 검사가 발산합니다.

## 정해지지 않은 것

- 분해 담당자, 실행 컴퓨터, 결과 보관 위치는 [미결 사항](../docs/검사환경-미결사항_v4.md) 22에서 정합니다. 변환된 에셋은 PR에 넣지 않고 팀 저장공간으로 공유합니다.
- CoACD `threshold`의 기본값은 시범 5개의 비교 결과로 정했습니다. 얇은 벽 에셋의 낙하·빗면 결과는 공식 검사 하네스에서 다시 확인해야 합니다.
