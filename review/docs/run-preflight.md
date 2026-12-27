# 평가 전에 등록된 실행과 영상 확인하기

검사팀이 정한 실행 목록에서 빠진 건과 중복된 건을 찾습니다. [결과 묶음 점검](결과_묶음_점검.md)은 등록 전에 파일을 확인합니다. 여기서는 등록 후 검토 API에 GET 요청만 보내며 배정과 회차 개설은 [평가 운영](공동평가_운영.md)에서 별도로 진행합니다.

## 로컬에서 따라 하기

[결과 검토 도구](../README.md)의 전용 로컬 DB를 준비합니다. 첫 터미널에서 아래 예제를 한 번 등록하고 서버를 엽니다. 이미 같은 예제를 등록했다면 서버만 엽니다.

```bash
cd review
uv run simasset-review import examples/settle-v4 --namespace guide-settle-v4 --origin fixture
uv run simasset-review serve --port 8765
```

두 번째 터미널에서 저장소 루트를 기준으로 실행합니다.

```bash
cd review
uv run python -m simasset_review.run_preflight examples/run-preflight.csv --url http://127.0.0.1:8765
```

영상이 없는 예제이므로 JSON에 `expected=1`, `passed=1`, `verified_videos=0`이 나오면 정상입니다.

## 실제 목록 만들기

[예제 CSV](../examples/run-preflight.csv)를 복사해 헤더와 순서를 그대로 두고 예정한 실행마다 한 행을 작성합니다. 현재 DB에서 목록을 역으로 만들면 빠진 실행을 찾지 못합니다.

| 열 | 작성 기준 |
| --- | --- |
| engine, asset, source_namespace | `mujoco` 또는 `isaac_sim`, 각 엔진에서 등록할 에셋 이름, 가져올 때 지정한 네임스페이스입니다. 같은 물체라도 등록명이 다르면 각각 적습니다. |
| test_type, condition, seed | 예를 들어 `drop,base,0`입니다. 다른 조건과 시드는 행을 나눕니다. |
| engine_variant, repeat | Isaac Sim에서는 예를 들어 `native,1`입니다. 해당 값이 없는 MuJoCo 실행은 두 칸을 비웁니다. |
| asset_version | 예상 에셋 해시입니다. 빈칸은 해시 존재만 검사하므로 원본과 변형본 구분이 중요하면 꼭 입력합니다. |
| common_version, common_hash | 버전과 해시를 각각 정확히 적습니다. 빈칸은 값이 없는 기존 자료에만 맞습니다. |
| videos | 필수 영상 파일명을 `clip_visual.mp4\|clip_collision.mp4`처럼 세로줄로 연결합니다. 비워도 등록된 영상은 모두 검사합니다. |
| origin | 등록 시 지정한 `team_shared`, `local_reproduction`, `fixture` 등의 출처입니다. |

첫 여덟 열 조합은 한 번만 적습니다. 계획 밖 조합은 집계하지 않습니다. 같은 조합의 등록이 여러 건이면 해시가 다르더라도 한 건을 임의로 택하지 않습니다. 결과의 실행 ID로 대상을 확인합니다.

원격은 신뢰하는 HTTPS 주소만 사용합니다. HTTP는 127.0.0.1과 [::1]에서만 허용합니다. Basic 인증이 필요하면 현재 셸에 `REVIEW_AUTH_USER`, `REVIEW_AUTH_PASSWORD`를 설정하고 `--auth`를 붙입니다. 주소에 비밀을 넣지 마세요. 프록시와 리디렉션은 사용하지 않습니다. 결과에는 실행 ID와 파일명이 있으므로 실제 목록과 결과는 저장소 밖에 보관합니다.

## 결과 읽기

- 종료 코드 0이면 모든 예정 행이 일치합니다. 등록 영상은 전부 내려받으면서 크기와 SHA-256을 대조합니다. 영상은 디스크에 남기지 않습니다. 대량 점검 전 전송량을 확인하세요.
- 종료 코드 1이면 `results[].issues`를 확인합니다. `missing`과 `duplicate`는 각각 실행 누락과 중복입니다. `execution_*`는 실행 상태, `protocol_mismatch`는 규약, `missing_video`와 `video_mismatch`는 각각 필수 영상 누락과 내용 불일치입니다. 한 건에 문제가 여럿일 수 있습니다.
- 종료 코드 2이면 입력이나 연결, API 응답을 확인하고 재시도합니다. 조회 중 등록이 진행되면 완료 후 다시 확인합니다.

영상이 실제로 재생되는지, 자세 재생 영상이 평가 용도에 맞는지, 판정에 필요한 지표가 있는지는 별도로 확인합니다. `source_status`와 `pose_replay`는 참고 정보로 표시합니다.
