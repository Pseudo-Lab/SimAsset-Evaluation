# 결과 검토 도구 컨테이너 환경

`review/` 결과 검토 도구와 Grafana를 Docker에서 실행합니다. 호스트에서는 Bash를 사용할 수 있는 터미널과 Docker Compose를 준비합니다. 로컬에서 검토 도구만 열려면 [결과 검토 도구 안내](../review/README.md#실행)의 전용 DB로 시작할 수 있습니다.

## 구성

| 서비스 | 내용 | 외부 포트 (`.env`) |
| --- | --- | --- |
| `db` | PostgreSQL 16. 컨테이너 안 `127.0.0.1:55438` | `DB_PORT` |
| `bootstrap` | `simasset-review init-db`, 처음 한 번 `scripts/grafana_readonly.py` 실행 후 종료 | 없음 |
| `app` | `simasset-review serve` (127.0.0.1:8765). VS Code 개발 컨테이너도 여기 붙습니다 | 없음 (proxy 경유) |
| `grafana` | Grafana OSS 13.3.1 (127.0.0.1:3015) | 없음 (proxy 경유) |
| `proxy` | nginx. 외부 포트를 받아 앱·Grafana로 전달 | `REVIEW_PORT`, `GRAFANA_PORT` |

앱 코드는 DB 주소가 `127.0.0.1`이어야 하고, 웹 서버도 `127.0.0.1`에만 연결하며, 접속 주소(Host)도 `127.0.0.1`·`localhost`만 받습니다. 그래서 모든 서비스가 `db` 컨테이너의 네트워크를 함께 쓰고(`network_mode: service:db`), 외부 포트는 `db` 서비스에서만 엽니다. `proxy`는 다음을 처리합니다.

- 검토 화면에 기본 인증(`REVIEW_AUTH_USER` / `REVIEW_AUTH_PASSWORD`)을 겁니다. 앱 자체에는 로그인이 없습니다.
- 앱으로 넘길 때 Host·Origin을 내부 주소로 바꿉니다. 그 전에 Origin이 접속 주소와 같은지 프록시가 먼저 확인하므로, 다른 사이트에서 보낸 저장 요청은 403으로 막힙니다.
- 화면과 대시보드에 고정된 `127.0.0.1:8765`, `127.0.0.1:3015` 링크를 `http://PUBLIC_HOST:포트`로 바꿔 보냅니다.

## 파일

```
.env                          # 실제 값 (Git 제외). 견본: .env.sample
.devcontainer/
  devcontainer.json           # VS Code: app 컨테이너에 연결
  docker/
    compose.sh                # .env를 연결해 docker compose 실행
    compose.yml
    app.Dockerfile            # Python 3.11 + uv.lock 의존성(/opt/venv) + psql 16 + ffmpeg + node
    app.Dockerfile.dockerignore
    bootstrap.sh
    nginx/review.conf.template
    nginx/40-review-auth.sh   # 기본 인증 파일 생성
    storage/                  # MinIO 공유 버킷 (compose와 별개)
      storage.sh              # 팀원: review/evidence 올리기·받기 (push / pull / list)
      sync.py
      import_remote.py        # 팀원: 내 결과를 서버 DB에 등록 (storage.sh import)
      setup-minio.sh          # 관리자, 처음 한 번: 버킷·버킷 전용 공용 계정 만들기
      setup_minio.py
      storage.Dockerfile      # MinIO 공식 Python SDK (mc는 오픈소스 배포 종료)
```

### MinIO 공유 버킷으로 결과 주고받기

`review/evidence` 폴더와 버킷이 같은 구조입니다. 예를 들어 버킷의 `results/<하네스>/...`는 로컬의 `review/evidence/results/<하네스>/...`입니다. 접속 정보는 `.env`의 `MINIO_*` 값을 씁니다.

버킷 구조는 [이슈 #6](https://github.com/Pseudo-Lab/SimAsset-Evaluation/issues/6)에서 정했습니다.

```
harness/<하네스>/                     # 하네스 코드
assets/{asset_id}/                    # 원본 에셋. 고친 에셋은 provenance.json 포함
results/<하네스>/                     # = DB namespace (예: simasset_env_v4.2, probe_env)
  {test}/{asset_id}/
    expected.json                     # 있어야 할 실행과 필수 파일. 올린 사람이 관리
    {material}_{condition}_seed{n}/   # 공통규약 v4 경로
```

하네스 보고서(`index.html`, `overview.png`, `all_summary.csv`), 로그, ZIP, 재현·비교용 재실행은 올리지 않습니다.

```bash
.devcontainer/docker/storage/storage.sh list                 # 버킷 내용 요약
.devcontainer/docker/storage/storage.sh list --files --prefix harness/   # 파일 경로 모두 보기
.devcontainer/docker/storage/storage.sh pull                 # 버킷에만 있거나 바뀐 파일 받기 (SHA-256 검증)
.devcontainer/docker/storage/storage.sh push                 # 로컬에만 있거나 바뀐 파일 올리기
.devcontainer/docker/storage/storage.sh pull --prefix results/simasset_env_v4.2/   # 일부만
.devcontainer/docker/storage/storage.sh push --dry-run       # 옮길 파일 수만 확인
.devcontainer/docker/storage/storage.sh verify               # 서버에 저장된 내용과 로컬 파일 대조 (내려받지 않음)
```

- 파일마다 SHA-256을 버킷에 함께 저장합니다. 이미 같은 파일은 건너뜁니다.
- 받을 때는 내려받은 내용을 검증한 뒤에만 저장합니다.
- 올릴 때마다 버킷 루트의 `manifest.json`에 전체 파일 목록·크기·SHA-256을 다시 씁니다.
- ZIP 파일은 올리지 않습니다. 압축을 푼 폴더만 공유합니다.
- `push`·`pull`은 파일을 지우지 않습니다. 버킷에서 빼야 할 때는 정확한 경로를 지정해 `storage.sh remove <경로>...`를 실행합니다. 버킷은 버전 관리가 켜져 있어, 지우거나 덮어쓴 파일도 이전 버전으로 남습니다.

MinIO 버킷과 공용 계정은 MinIO 관리자가 처음 한 번만 만듭니다. `.env`의 `MINIO_ACCESS_KEY`·`MINIO_SECRET_KEY`에 관리자 키를 잠시 넣고 `.devcontainer/docker/storage/setup-minio.sh`를 실행합니다. 스크립트가 하는 일은 다음과 같습니다.

1. 버킷을 만들고 버전 관리를 켭니다.
2. 그 버킷에서만 읽기·쓰기·삭제하고 버전 영구 삭제는 거부하는 정책과 계정을 만듭니다.
3. 새 키로 권한을 확인한 뒤 `.env`의 두 키를 새 계정 키로 바꿉니다.

팀원은 `.env.sample`의 MinIO 항목에 받은 값만 채웁니다.

### 다른 컴퓨터에서 결과를 서버 DB에 등록하기

`push`로 MinIO에 올린 파일은 검토 화면과 Grafana에 나오지 않습니다. 두 화면은 DB를 읽으므로 DB에 등록해야 합니다. 팀원 컴퓨터에 있는 결과를 `import`로 보내면 서버가 검증하고 DB에 등록합니다. 영상 등 근거 파일도 서버에 저장됩니다. `.env`에 서버의 `PUBLIC_HOST`, `PUBLIC_REVIEW_PORT`, `REVIEW_AUTH_USER`, `REVIEW_AUTH_PASSWORD`가 필요합니다.

```bash
.devcontainer/docker/storage/storage.sh import results/<하네스>/<검사> --dry-run   # 보낼 실행 수만 확인
.devcontainer/docker/storage/storage.sh import results/<하네스>/<검사>
```

- `results/<하네스>/` 아래에서는 `<하네스>`가 namespace입니다. 다른 폴더는 `--namespace`를 적습니다. `origin` 기본값은 `team_shared`입니다.
- 먼저 `audit`으로 확인합니다.
- 다시 실행해도 이미 등록한 실행은 `duplicate`가 됩니다. 내용이 다르면 `conflict`로 남고 기존 실행은 바뀌지 않습니다. 새 내용으로 바꾸려면 [DB에서 실행 지우기](#db에서-기록-고치기와-지우기)로 기존 실행을 지운 뒤 다시 등록합니다.
- `import`는 버킷에 올리지 않습니다. 파일을 공유하려면 `push`도 실행합니다.
- 일반 묶음은 서버 컴퓨터에서 아래 `simasset-review import`를 쓸 수 있습니다.
- [관절·복수 강체·연체 추가 검사](../review/docs/결과_묶음_점검.md#추가-검사에서-팀-서버로-보내는-파일)는 `results/isaac_extra-<묶음>/`을 사용합니다. 원본을 MinIO에 먼저 올리고 `storage.sh import`로 결과 요약과 MP4, 원본 경로·해시 명세만 보냅니다. 이때 MinIO 접속 설정도 필요합니다. `--dry-run`으로 전송 크기를 확인합니다. 실행당 256 MiB 한도이며 26 GB 이상은 경고합니다. 실제 서버 전송의 HTTP 타임아웃은 120초입니다.

데이터 위치:

- PostgreSQL 데이터: Docker 볼륨 `simasset-review_pgdata`
- 가져온 파일 사본·Grafana 설정과 데이터: `review/.state/` (기존 위치, Git 제외)
- 가져올 결과 폴더: `.env`의 `SIMASSET_RESULTS_DIR` → 컨테이너 안 `/data/results` (읽기 전용)

## 실행

저장소 루트에 `.env`를 준비합니다. 처음이면 [설정 견본](../.env.sample)을 `.env`로 복사하고, `SIMASSET_RESULTS_DIR`에는 호스트에서 결과가 있는 폴더의 절대 경로를 적습니다. `PUBLIC_HOST`는 호스트명 또는 IP이며, 브라우저에서 쓰는 포트는 `PUBLIC_REVIEW_PORT`와 `PUBLIC_GRAFANA_PORT`입니다. 로컬에서만 점검할 때는 `BIND_ADDRESS=127.0.0.1`로 지정합니다.

아래 명령은 저장소 루트에서 실행합니다.

```bash
.devcontainer/docker/compose.sh up -d --build   # 처음 또는 이미지 변경 시
.devcontainer/docker/compose.sh ps
.devcontainer/docker/compose.sh logs -f app
.devcontainer/docker/compose.sh down            # 중지 (데이터 유지)
```

접속 주소는 아래 변수로 정해집니다. 공유기에서 외부 포트를 이 컴퓨터의 `REVIEW_PORT`·`GRAFANA_PORT`·`DB_PORT`로 넘기면(포트 포워딩) 외부에서도 접속할 수 있습니다.

| 대상 | 외부 (`PUBLIC_HOST`) | 내부망 (이 컴퓨터 IP) |
| --- | --- | --- |
| 결과 검토 (기본 인증) | `http://PUBLIC_HOST:PUBLIC_REVIEW_PORT` | `http://<내부 IP>:REVIEW_PORT` |
| Grafana | `http://PUBLIC_HOST:PUBLIC_GRAFANA_PORT/d/simasset-local-review` | `http://<내부 IP>:GRAFANA_PORT` |
| Grafana 에셋별 측정값 비교 | `http://PUBLIC_HOST:PUBLIC_GRAFANA_PORT/d/simasset-asset-compare` | `http://<내부 IP>:GRAFANA_PORT/d/simasset-asset-compare` |
| PostgreSQL (`simasset_review`, `POSTGRES_USER`) | `PUBLIC_HOST:<DB 외부 포트>` | `<내부 IP>:DB_PORT` |

에셋별 측정값 비교 대시보드는 검사·지표·조건을 고르면 에셋마다 대표값·분포와 전체 중앙값에서 먼 실행을 보여 줍니다. 값은 공통규약의 단위(mm, mm/s, °, %)로 표시하고, 0/1 지표는 1인 실행의 비율로 보여 줍니다. 판정은 결과 검토 화면에서 영상으로 남깁니다. 화면 구성과 읽는 법은 [에셋별 측정값 비교 안내](../review/docs/에셋별_측정값_비교.md)에 있습니다.

실제 주소와 외부 포트 번호는 공개 저장소·이슈·PR에 적지 말고 팀 안에서만 공유합니다.

`REVIEW_PORT`·`GRAFANA_PORT`·`DB_PORT`는 이 컴퓨터에서 여는 포트이고, `PUBLIC_REVIEW_PORT`·`PUBLIC_GRAFANA_PORT`는 브라우저가 쓰는 외부 포트입니다. 화면 사이 링크와 Grafana 주소는 `PUBLIC_HOST`와 `PUBLIC_*_PORT`로 만듭니다. 그래서 내부망에서 접속해도 링크는 외부 주소를 가리킵니다.

`PUBLIC_HOST`나 포트를 바꾸면 다시 적용합니다.

```bash
.devcontainer/docker/compose.sh up -d
```

## OpenAI 기능 켜기 (선택)

사례 의미 검색과 AI 의견은 기본값이 꺼짐입니다. 서버에서 켤 때는 저장소 밖 **홈 폴더에 파일 두 개**를 둡니다. 두 파일 모두 `chmod 600`으로 본인만 읽게 하고 저장소에 올리지 않습니다.

`~/SimAsset-OpenAI.env`에는 키를 넣습니다. 앞은 의미 검색용, 뒤는 AI 의견용입니다.

```text
OPENAI_API_KEY=<키>
SIMASSET_HINT_API_KEY=<키>
```

`~/SimAsset-AI.yml`은 두 기능을 켜고 위 파일을 앱에만 전달합니다.

```yaml
services:
  app:
    env_file:
      - ${HOME}/SimAsset-OpenAI.env
    environment:
      SIMASSET_CASE_OPENAI: "1"
      SIMASSET_AI_HINTS: "1"
      OPENAI_API_KEY: !reset null
      SIMASSET_HINT_API_KEY: !reset null
```

`compose.sh`는 `~/SimAsset-AI.yml`이 있으면 항상 함께 읽습니다. `-f`를 따로 붙이지 않아도 앱을 다시 만들 때 두 기능이 유지됩니다. 파일을 넣거나 고친 뒤에는 앱만 다시 만듭니다.

```bash
.devcontainer/docker/compose.sh up -d --no-deps --force-recreate app
```

- 한 기능만 끄려면 해당 값을 `"0"`으로 바꾸고, 모두 끄려면 `SimAsset-AI.yml`의 이름을 바꾼 뒤 위 명령을 실행합니다.
- 두 파일은 `compose.sh`를 실행하는 계정의 홈 폴더에 둡니다. `compose.sh`를 거치지 않는 VS Code **Reopen in Container**로 앱을 다시 만들면 두 기능이 꺼지므로 위 명령을 다시 실행합니다.
- 키가 만료되거나 거부되면 화면에 경고만 나오고 키워드 검색과 루브릭별 점검은 계속 됩니다. 새 키로 파일을 고친 뒤 위 명령을 실행합니다.
- `compose.sh config`는 키를 그대로 출력하므로 결과를 공유하지 않습니다.
- 외부로 보내는 내용은 [의미 검색](../review/README.md#실패-사례-검색)과 [AI 의견](../review/README.md#회차-마감-후-루브릭별-점검과-ai-의견) 안내에서 확인합니다.

## 결과 가져오기와 테스트

결과 폴더와 예상 목록을 호스트의 `SIMASSET_RESULTS_DIR` 아래에 둡니다. 컨테이너에서는 이 폴더를 `/data/results`로 읽습니다. 아래 명령의 경로를 실제 배치와 목록 이름으로 바꾼 뒤 먼저 `audit` 결과를 확인합니다. 오류 코드와 인계할 항목은 [결과 묶음 점검](../review/docs/결과_묶음_점검.md)을 참고하세요.

```bash
.devcontainer/docker/compose.sh exec app simasset-review audit /data/results/<batch> --expected /data/results/<expected.json>
.devcontainer/docker/compose.sh exec app simasset-review import /data/results/<batch> \
  --recursive --namespace shared-incline-20261117 --origin team_shared

.devcontainer/docker/compose.sh exec app pytest -q
.devcontainer/docker/compose.sh exec app sh -c 'node --test tests/*.test.mjs'
.devcontainer/docker/compose.sh exec app python scripts/build_grafana_languages.py --check
```

### 팀 공유 샘플 묶음 (가져오기 완료)

`SimAsset_결과검토_재현묶음_20261118_v3.zip`(홈 검사 샘플 6건, 영상 8개)의 결과는 `results/probe_env/probe/`에 있습니다. 묶음의 `읽어주세요.md`와 `검증목록.json`은 샘플 수정 내역이라 `results/probe_env/`에 함께 두었고, 묶음의 `expected.json`은 에셋 폴더마다 나눴습니다. 같은 명령을 다시 실행하면 6건 모두 `duplicate`로 처리됩니다.

```bash
P=/data/results/results/probe_env/probe
for a in mug_cad bowl_cad solid_cyl; do
  .devcontainer/docker/compose.sh exec app simasset-review audit "$P/$a" --expected "$P/$a/expected.json"
done
.devcontainer/docker/compose.sh exec app simasset-review import "$P" --recursive \
  --namespace probe_env --origin local_reproduction
```

### 공유 하네스로 결과 만들기 (영상 포함)

앱 이미지에는 OSMesa가 들어 있어 화면 없이 MuJoCo 영상을 만듭니다(`MUJOCO_GL=osmesa`, llvmpipe 소프트웨어 렌더링, CPU 물리). 팀에서 공유한 ZIP을 `review/evidence/harness/` 아래에 풀고 실행합니다. 출력은 쓰기 가능한 `/workspace/review/evidence/...`로 지정하고, 가져올 때는 같은 폴더를 `/data/results/...`로 읽습니다.

```bash
unzip probe_env.zip -d review/evidence/harness/
.devcontainer/docker/compose.sh exec app python scripts/probe_check.py \
  --source /workspace/review/evidence/harness/probe_env \
  --output /workspace/review/evidence/runs/probe-check-01 --video
.devcontainer/docker/compose.sh exec app simasset-review audit /data/results/runs/probe-check-01/results \
  --expected /data/results/runs/probe-check-01/expected.json
.devcontainer/docker/compose.sh exec app simasset-review import /data/results/runs/probe-check-01/results \
  --recursive --namespace probe-check-01 --origin local_reproduction
```

빗면 검사는 `review/docs/환경비교_실행안내.md`의 `scripts/benchmark.py source ... --video`를 같은 방식으로 실행합니다. 이렇게 만든 재현용 결과는 버킷에 올리지 않으므로 `push` 전에 `runs/`를 빼거나 `--prefix`로 올릴 범위를 정합니다.

기능 시험용 결과는 `--origin fixture`로 구분하세요. DB를 완전히 비우려면 `compose.sh down -v`로 볼륨을 지워야 하며, 그러면 모든 결과와 판정이 사라집니다.

### DB에서 기록 고치기와 지우기

`POSTGRES_USER` 계정으로 접속하면 `review` 스키마의 기록을 직접 고치거나 지울 수 있습니다. 되돌리는 기능이 없으므로 먼저 백업합니다.

```bash
mkdir -p review/.state/backups
.devcontainer/docker/compose.sh exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > review/.state/backups/<이름>.dump
```

실행 하나를 지울 때는 딸린 기록부터 지웁니다. 실행 ID(`run_id`)는 검토 화면 주소나 Grafana 표에 있습니다.

```sql
BEGIN;
DELETE FROM review.run_judgments   WHERE run_id = '<run_id>';
DELETE FROM review.run_metrics     WHERE run_id = '<run_id>';
DELETE FROM review.run_artifacts   WHERE run_id = '<run_id>';
DELETE FROM review.import_attempts WHERE run_id = '<run_id>';
DELETE FROM review.test_runs       WHERE run_id = '<run_id>';
COMMIT;
```

- 지운 뒤 같은 결과를 다시 등록하면 같은 `run_id`로 들어갑니다.
- 서버에 저장된 영상 등 파일 사본(`review/.state/`)과 MinIO 버킷의 파일은 그대로 남습니다.
- 결과를 새로 넣을 때는 SQL 대신 `import`를 씁니다. 직접 넣으면 파일 검증과 영상 저장이 빠집니다.

## VS Code 개발 컨테이너

이 폴더를 VS Code로 열고 **Reopen in Container**를 선택합니다. `app` 컨테이너에 `/workspace`로 연결되고, Python 인터프리터는 `/opt/venv/bin/python`입니다. 컨테이너를 닫아도 서비스는 계속 실행됩니다.

## 계정·비밀번호 변경

| 대상 | 변경 방법 |
| --- | --- |
| 검토 화면 기본 인증 | `.env`의 `REVIEW_AUTH_*` 수정 → `compose.sh up -d --force-recreate proxy` |
| Grafana 관리자 | `.env`의 `GRAFANA_ADMIN_PASSWORD`는 Grafana 데이터가 처음 만들어질 때만 적용됩니다. 이미 만들어졌으면 아래 명령으로 바꾼 뒤 `.env`도 같게 맞춥니다. |
| PostgreSQL | `POSTGRES_PASSWORD`는 볼륨이 처음 만들어질 때만 적용됩니다. 아래 명령으로 바꾼 뒤 `.env`를 수정하고 `compose.sh up -d`로 앱을 다시 만듭니다. 비밀번호는 URL에 들어가므로 영문·숫자·`-`·`_`만 씁니다. |

```bash
# Grafana 관리자 비밀번호
.devcontainer/docker/compose.sh exec grafana sh -c \
  'grafana cli --homepath "$GF_PATHS_HOME" --config "$GF_PATHS_CONFIG" admin reset-admin-password <새 비밀번호>'

# PostgreSQL 비밀번호
.devcontainer/docker/compose.sh exec db psql -U simasset_dev -d simasset_review \
  -c "ALTER ROLE simasset_dev PASSWORD '<새 비밀번호>'"
```

`review/.state/grafana/local-login.json`은 `grafana_readonly.py`가 만든 값입니다. 이 환경에서는 `.env`의 Grafana 관리자 값이 우선하므로 그 파일의 비밀번호는 쓰이지 않습니다.

Grafana 읽기 전용 DB 계정(`simasset_grafana_reader`)을 다시 만들려면 다음을 실행합니다.

```bash
.devcontainer/docker/compose.sh run --rm -e GRAFANA_RECONFIGURE=1 bootstrap
.devcontainer/docker/compose.sh restart grafana
```

## 보안 주의

- `BIND_ADDRESS=0.0.0.0`이면 `REVIEW_PORT`·`GRAFANA_PORT`·`DB_PORT`가 외부에 열립니다. 기본값 `admin/admin`은 바로 바꾸세요.
- `DB_PORT`는 PostgreSQL 관리자 계정(`POSTGRES_USER`)으로 접속됩니다. 외부 접속이 필요 없으면 `compose.yml`의 `db.ports`에서 DB 포트 줄을 지우거나, `.env`의 `BIND_ADDRESS=127.0.0.1`로 모든 포트를 이 컴퓨터 안으로 제한할 수 있습니다.
- 통신은 HTTP 평문입니다. 외부에서 쓰려면 앞단에 HTTPS를 두는 것을 권장합니다.
