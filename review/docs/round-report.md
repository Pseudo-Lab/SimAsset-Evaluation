# 공개 비교 회차 집계

`round-report`는 같은 시점에 저장한 공동 검토 응답으로 로컬 보고서용 JSON을 만듭니다. 회차의 현재 공개 여부나 링크 상태를 직접 조회하지 않습니다. 수집 시각의 공개 범위를 사용하므로 다시 배포하거나 공유하기 전에 새 스냅샷으로 갱신하고 공개 범위를 확인하세요.

## 합성 예시 실행

저장소의 `review/`에서 실행합니다.

```sh
uv run simasset-review round-report examples/round-report.example.json > /tmp/simasset-round-report.json
uv run --extra test pytest -q tests/test_round_report.py
```

예시는 공개 사례 5건, 고정 의견 14건(통과 9·불통과 4·보류 1), 불통과 의견이 있는 사례 3건입니다. 팀 미확정 목록에는 불통과 의견 1명인 사례와 2명인 사례가 각각 1건 있습니다. 팀 보류 1건은 팀 결론 확정입니다.

## 입력 JSON

[합성 입력](../examples/round-report.example.json)은 봉투와 API 응답이 어떻게 결합되는지 보여 줍니다. 한 파일에 한 출처와 기준 시각을 사용하세요.

| 필드 | 값과 출처 |
| --- | --- |
| `schema_version` | `1` |
| `source` | `kind`는 예시 `synthetic` 또는 승인된 캡처 `public_snapshot`. `label`은 식별용 이름이며 `captured_at`은 시간대가 있는 ISO 8601 시각입니다. |
| `cases[].variant_id` | 공동 검토 목록의 `files[].variant_id`. 동일 사례의 상세 요청 경로와 일치시킵니다. |
| `cases[].shared_review` | 같은 사례·회차의 `GET /api/variants/{variant_id}/shared-review?round_id=…` 응답. 공개 건은 `round_id`, `asset`, `asset_hash`, `rubric_version`, `status`, `outcomes`, `reasons`, `without_structured_reason`, `runs`, `scenes`를 사용합니다. 평가자별 `opinions`는 수집본에서도 제거하세요. |
| `cases[].team_decision` | 선택. 같은 사례·회차의 `GET /api/variants/{variant_id}/team-decision?round_id=…`에서 `available`, `closed_at`, `decision.outcome`, `decision.details`의 `kind`, `round_id`, `asset_hash`, `evidence`만 사용합니다. `discussions`는 비었는지만 확인하므로 텍스트와 이름을 제거하고, 이력이 있으면 `[{}]`로 줄일 수 있습니다. 응답이나 `decision` 필드가 없거나 `available: false`면 팀 상태를 `unknown`으로 둡니다. `closed_at`이 명시적으로 `null`인 응답에 확정 결론이 들어오면 해당 결론은 미확인입니다. `closed_at`이 생략되면 마감 시점만 미제공으로 두고 결론의 나머지 조건을 검사합니다. |
| `cases[].team_reason` | 선택. 공개 검토를 마친 **팀 결론 사유** 텍스트만 기입합니다. API의 자유입력 메모를 자동으로 복사하지 않습니다. |
| `cases[].artifact_checks` | 선택. 미리 확인한 파일 ID별 HTTP 상태입니다. `403` 권한 제한, `404` 조회 불가, `409` 무결성 오류를 서로 구분합니다. `200`·`206`을 기록할 수 있습니다. 값이 없으면 미확인입니다. |
| `run_details` | 선택. 고정 실행의 `GET /api/runs/{run_id}` 응답에서 `run_id`, `variant_id`, `asset_version`, `source_namespace`, `test_type`, `config.condition`, `config.common_hash`, `seed`, `execution_status`, `metrics`를 사용합니다. 고정 목록과 ID·버전·조건·시드·규약 해시가 맞아야 합니다. |

세션·토큰, 평가자 이름과 개인 메모, 저장 경로 및 원본 자료는 입력에서 제거합니다. 작성자가 직접 입력하는 출처 이름과 승인된 팀 사유에도 비공개 식별 정보를 넣지 마세요. 비교 상세를 받지 못한 사례는 이 입력의 분모에 포함되지 않습니다.

## 출력 JSON

| 필드 | 읽는 방법 |
| --- | --- |
| `source`, `summary`, `rounds[]` | 출처·시각, 공개 사례 수, 고정 의견 수와 분포, 불통과 의견 포함 사례 수, 팀 상태별·결론별 건수입니다. 입력에 포착된 공개 사례가 분모입니다. 전체 배정 수·미제출 수는 이 응답에서 계산할 수 없습니다. |
| `cases[]` | `round_id`·`variant_id`·`asset_hash`로 연결하는 공개 사례 한 행입니다. 같은 회차·파일의 동일 응답은 한 번만 셉니다. 공개 상태·버전·보고서 값이 충돌하는 중복 입력은 오류로 종료합니다. 통과·불통과가 모두 있으면 `mixed`, 그 외에 개인 보류가 있으면 `hold`여야 합니다. 단일 결론 분포의 상태는 `agreement` 또는 `different_reasons`입니다. 상태와 분포가 모순되면 입력 오류로 종료합니다. 같은 이름의 변형과 다른 회차는 각각 남습니다. |
| `recheck.one_fail[]`, `recheck.two_fail[]` | 팀 미확정(`unconfirmed`, `discussion_continues`) 사례 중 불통과 의견이 각각 1명·2명인 목록입니다. `fail_share`의 분모는 그 사례의 고정 의견 수입니다. 팀 상태 미확인 사례는 후보에 넣지 않습니다. |
| `evidence[]` | 사례별 선택형 사유, 고정 실행·파일, 서버가 묶은 인용 장면 및 팀 결론입니다. `seconds: null`은 시점 미기록입니다. `0`은 기록된 시작점입니다. 영상은 재생 초, 시계열은 시뮬레이션 초입니다. 렌더러가 링크를 만들 때는 `run_id`와 `artifact_id`를 사용합니다. |
| `quality[]`, `excluded` | 공개 사례의 근거·실행·측정 점검과, 공개 전·근거 확인 필요 사례를 제외한 익명 건수입니다. 서버가 공통규약 혼재를 표시했거나 한 사례의 고정 실행 해시가 서로 다르면 `excluded.mixed_common_protocol`에 셉니다. 해시 기록이 있는 실행과 없는 실행이 섞여도 같은 규칙을 적용합니다. 제외한 사례의 식별자와 상세는 출력하지 않습니다. 팀 불통과·팀 보류의 고정 근거가 비어 있거나 미제공이면 `team_evidence_missing`, 마감 전 팀 확정 응답은 `team_decision_before_close`를 기록합니다. 해당 팀 결과는 미확인으로 집계합니다. |

`runs[].jitter`는 고정된 `settle` 실행에 적용합니다. 유효한 API `metric_value`의 단위가 `m/s`면 1,000을 곱하고, `mm/s`면 값을 그대로 둡니다. 기록된 0도 유지합니다. 지표가 빠졌거나 API에 미산출로 기록되면 `not_reported`, 무효 관측은 `invalid`, 유효하다고 표시됐지만 단위가 지원되지 않으면 `invalid_unit`입니다. 실행 오류·건너뜀은 `not_run`, 실행 상세 없음은 `unavailable`입니다. 다른 검사는 `not_applicable`로 표시하며 지터 품질 항목을 추가하지 않습니다. 공개 비교에는 개별 의견과 지터 값의 연결이 없으므로 지터 정상 여부나 합격 기준을 집계하지 않습니다.
