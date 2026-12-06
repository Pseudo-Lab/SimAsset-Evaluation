---
name: server-guide
description: Answer questions about the SimAsset-Evaluation MinIO bucket, Grafana dashboards, review screen, and PostgreSQL database. Use when a teammate asks how to connect, what to put in .env, how to upload, list, download or delete files, how to register results in the server DB, where data is shown, what a table or view holds, or why something does not work.
---

# MinIO·Grafana·PostgreSQL 안내

## 답하는 방법

1. 아래 표에서 질문에 맞는 기준 문서를 찾아 읽고, 명령과 옵션은 실제 파일과 대조한 뒤 답합니다. 이 스킬과 문서가 다르면 문서와 코드를 따릅니다.
2. 질문한 사람이 **팀원(서버에 접속만 함)** 인지 **서버를 띄우는 사람**인지에 따라 답이 다릅니다. 분명하지 않으면 팀원 기준으로 답하고 그렇게 적습니다.
3. 확인한 것과 추측을 구분합니다. 모르거나 값이 필요하면 **세욱에게 DM으로 물어보라고** 안내합니다.

| 질문 | 기준 문서 |
| --- | --- |
| 어떤 값을 넣어야 하나 | [`.env.sample`](../../../.env.sample) |
| MinIO 올리기·받기·조회·삭제, DB 등록 | [컨테이너 안내](../../../.devcontainer/README.md), [`sync.py`](../../../.devcontainer/docker/storage/sync.py), [`import_remote.py`](../../../.devcontainer/docker/storage/import_remote.py) |
| 접속 주소·포트, 서버 실행, 비밀번호 변경 | [컨테이너 안내](../../../.devcontainer/README.md), [`compose.yml`](../../../.devcontainer/docker/compose.yml) |
| 검토 화면, 판정, 지원하는 검사 | [결과 검토 안내](../../../review/README.md) |
| DB 테이블과 뷰 | [`schema.sql`](../../../review/src/simasset_review/schema.sql) |
| Grafana 패널과 SQL | [`review/grafana/`](../../../review/grafana) |
| 결과 파일 형식, 오류 코드 | [공통규약 v4](../../../docs/검사환경-공통규약-전체본_v4.md), [결과 묶음 점검](../../../review/docs/결과_묶음_점검.md) |
| 버킷 폴더 구조와 namespace | [컨테이너 안내](../../../.devcontainer/README.md)의 버킷 구조, 정한 배경은 [이슈 #6](https://github.com/Pseudo-Lab/SimAsset-Evaluation/issues/6) |

## 지킬 것

- `.env`는 읽거나 출력하지 않습니다. 변수 이름과 뜻은 `.env.sample`로 설명하고, 값이 맞는지는 사용자가 직접 확인하게 합니다.
- 주소, 외부 포트, 비밀번호, 키를 답변·이슈·PR·커밋에 적지 않습니다.
- 질문에 답할 때는 조회만 합니다. 올리기, 삭제, DB 등록·수정, 서버 재시작은 사용자가 요청했을 때만 하고, 실행 전에 대상을 확인합니다.
- DB 기록은 `POSTGRES_USER` 계정으로 고치거나 지울 수 있고 되돌리는 기능은 없습니다. 사용자가 요청한 경우에만, 대상 `run_id`를 확인하고 백업한 뒤 실행합니다. 시험 자료를 팀 서버 DB에 넣지 않습니다.

## 무엇이 어디에 있나

| | MinIO | PostgreSQL | 검토 화면 | Grafana |
| --- | --- | --- | --- | --- |
| 하는 일 | 파일 공유 | 측정값·실행 정보·판정 저장 | 영상·그래프 보기, 판정 | 요약 조회 |
| 넣는 방법 | `storage.sh push` | `storage.sh import` | 화면에서 판정 입력 | 없음 (DB를 읽음) |
| 접속 | `MINIO_*` | `DB_PORT`, `POSTGRES_*` | 브라우저, `REVIEW_AUTH_*` | 브라우저, 받은 계정 |

`push`만 하면 검토 화면과 Grafana에 나오지 않습니다. 두 화면은 DB를 읽으므로 `import`도 해야 합니다. 영상은 DB 등록 때 서버에 저장된 파일을 보여 줍니다.

## `.env` 값 (팀원)

| 하려는 일 | 세욱에게 받는 값 | 견본 그대로 |
| --- | --- | --- |
| MinIO 올리기·받기·조회·삭제 | `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY` | `MINIO_BUCKET` |
| 결과를 서버 DB에 등록 | `PUBLIC_HOST`, `PUBLIC_REVIEW_PORT`, `REVIEW_AUTH_USER`, `REVIEW_AUTH_PASSWORD` | |
| psql·DBeaver로 DB 접속 | `PUBLIC_HOST`, `DB_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `POSTGRES_DB` |

`PUBLIC_HOST`는 서버 주소이고, `PUBLIC_REVIEW_PORT`와 `DB_PORT`는 서버의 **외부** 포트입니다. 나머지 변수는 서버를 직접 띄울 때 씁니다.

## MinIO

`.devcontainer/docker/storage/storage.sh` 뒤에 붙입니다. Docker가 필요하고 Windows에서는 WSL에서 실행합니다.

| 명령 | 하는 일 |
| --- | --- |
| `list`, `list --files`, `--prefix <경로>` | 요약, 파일 경로 모두 보기, 일부만 |
| `pull`, `push`, `--dry-run` | 받기, 올리기, 세기만 |
| `verify` | 버킷과 로컬 파일 대조 |
| `remove <파일 경로>...` | 정확한 파일 경로만 지움. 이전 버전은 버킷에 남음. 도구에 복원 명령은 없음 |
| `import <폴더>` | 내 결과를 서버 DB에 등록 (MinIO에는 올리지 않음) |

`push`는 같은 경로의 다른 내용을 덮어쓰고, 버킷에 없는 로컬 파일을 다시 올립니다. 공용 키라서 다른 사람 파일도 지울 수 있으니 경로를 확인합니다.

## Grafana

- 기본 대시보드는 `simasset-local-review`(한국어), `simasset-local-review-en`(영어)입니다.
- 화면에서 저장하거나 지울 수 없습니다. 한국어판은 `review/grafana/dashboard.json`을 고치고, 영어판은 `review/scripts/grafana.en.json`의 번역과 `review/scripts/build_grafana_languages.py`로 만들어 PR로 올립니다. 병합한 뒤 서버에 반영해야 보입니다.
- Grafana DB 계정은 `v_run_metrics`, `v_test_coverage`, `v_current_judgments` 뷰만 읽습니다.

## PostgreSQL

- 접속 명령과 DBeaver 설정은 `.env.sample`의 PostgreSQL 항목에 있습니다. 스키마는 `review`입니다.
- 테이블: `assets`, `asset_variants`(에셋 버전), `test_protocols`, `test_cases`(조건), `test_runs`(실행), `metric_definitions`, `run_metrics`(측정값), `run_artifacts`(파일), `run_judgments`(판정), `import_attempts`(등록 기록).
- 값은 SI 단위로 저장하고 원본 값과 단위도 함께 남깁니다.
- 결과 등록은 SQL로 직접 넣지 말고 `storage.sh import`를 씁니다. 직접 넣으면 파일 검증과 영상 저장이 빠집니다.
- 실행을 고치거나 지우는 방법(백업, 지우는 순서)은 컨테이너 안내의 "DB에서 기록 고치기와 지우기"에 있습니다. 지운 뒤 다시 등록하면 같은 `run_id`로 들어갑니다.

## 자주 겪는 문제

| 증상 | 확인할 것 |
| --- | --- |
| 올렸는데 화면에 없음 | `push`만 했는지 확인하고 `import` 실행 |
| `duplicate` | 이미 등록된 같은 결과. 정상 |
| `conflict` | 같은 namespace와 실행 ID에 다른 내용. 기존 실행은 그대로이므로 어느 결과가 맞는지 확인하고, 새 결과가 맞으면 기존 실행을 지운 뒤 다시 등록 |
| `invalid` | 함께 나온 메시지와 오류 코드 표 확인. `audit`으로 먼저 점검 |
| `import` 로그인 실패 | `REVIEW_AUTH_USER`, `REVIEW_AUTH_PASSWORD` |
| `import` 연결 실패 | `PUBLIC_HOST`, `PUBLIC_REVIEW_PORT`가 서버의 외부 값인지, 서버가 켜져 있는지 |
| `import`에서 HTTP 405·413 | 서버에 등록 기능이 아직 적용되지 않았을 수 있음 |
| MinIO 연결 실패 | `MINIO_ENDPOINT` 주소와 포트, 그 네트워크에서 접속되는지 |
| psql 연결 실패 | `DB_PORT`가 외부 포트인지, `sslmode=disable`을 썼는지 |
| Grafana에서 `permission denied` | 위 뷰 3개만 조회 가능 |
| 영상이 없음 | 결과 폴더에 영상이 있는지 확인. v4.2 하네스 기본 설정은 seed 0만 영상을 만듦 |
