"""Render the Korean handoff for a computed engine asset quality audit."""
from collections import Counter

SCOPE_LABELS = {
    "paired_mass_agree_friction_unconfirmed": "질량 일치 · 접촉조건 미확인",
    "paired_mass_different": "질량 차이 · 접촉조건 미확인",
    "usd_only": "USD 단독",
}


def render_report(report):
    summary = Counter(report["summary"])
    diagnostics = report["diagnostics"]
    assets = report["assets"]
    flags = Counter(flag for row in assets for flag in row["quality_flags"])
    proposals = []
    for row in report["proposals"]:
        selected = [item for item in assets if item["short_id"] == row["short_id"]]
        scope = ", ".join(SCOPE_LABELS[item["comparison_scope"]] for item in selected)
        mass = ", ".join(f'{item["usd_kg"]} / {item["mjcf_mass_kg"]}' for item in selected)
        ids = "<br>".join(f'`{item}`' for item in row["mujoco_result_ids"])
        variants = "<br>".join(f'`{item}`' for item in row["json_mass_variant_paths"])
        proposals.append(
            f'| {row["short_id"]} | {scope or "비교표 범위 밖"} | {mass or "—"} | {ids or "—"} | {variants or "—"} |'
        )
    shape_diff = [item["short_id"] or item["asset_id"] for item in assets if "reported_bbox_dimensions_differ" in item["quality_flags"]]
    multi = [item["short_id"] or item["asset_id"] for item in assets if "usd_multiple_rigid_bodies" in item["quality_flags"]]
    unresolved = [item for item in assets if "usd_unresolved_dependency" in item["quality_flags"]]
    dependencies = sorted({ref for item in unresolved for ref in (item["references"] or "").split()})
    issues = [
        f'- `{item["asset_id"]}` — {", ".join(flag for flag in item["quality_flags"] if flag.endswith("_mismatch"))}'
        for item in assets if any(flag.endswith("_mismatch") for flag in item["quality_flags"])
    ]
    raw_distinct = len({
        run["run_id"] for row in assets for run in row["verification"]["mujoco"]["raw_runs"]
    })
    raw_audit = diagnostics["mujoco_staged_drop_bundle_audit"]
    raw_audit_line = (
        f'기존 검토 도구의 원본 형식 검증은 계획 대비 {raw_audit["valid_count"]}/{raw_audit["expected_count"]}개가 유효했습니다. '
        if raw_audit else ""
    )
    unbound = [item["short_id"] or item["asset_id"] for item in assets if item["unbound"]]
    usd_only_groups = Counter(item["group"] for item in assets if item["comparison_scope"] == "usd_only")
    usd_only_label = ", ".join(f"{group} {count}종" for group, count in usd_only_groups.items())
    boxcutter = next((item for item in assets if item["short_id"] == "N00996"), None)
    boxcutter_bounds = boxcutter and boxcutter["verification"]["shape"]["usd_authored_collision_aabb_extent_mm"]
    boxcutter_line = (
        f' N00996의 원본 USD 충돌 메시 경계 상자에서 가장 긴 축은 {max(boxcutter_bounds):,.1f} mm입니다.'
        if boxcutter_bounds else ""
    )
    return f"""# Isaac Sim · MuJoCo 에셋 데이터 품질점검

12월 16일 대응표 {summary["assets"]}종을 기준으로 USD와 MuJoCo 결과 목록을 대조했습니다.
짝이 있는 {summary["paired"]}종 중 질량이 다른 에셋은 {summary["paired_mass_different"]}종이고,
기록 질량이 일치하는 {summary["paired_mass_agree_friction_unconfirmed"]}종도 엔진 간 접촉조건 동등성 확인이 남아 있습니다.
나머지 {summary["usd_only"]}종은 USD 단독 검사 범위입니다. 이번 비교표에 LIBERO는 포함되지 않았습니다.

## 원본과 경로 점검

- USD 목록과 인덱스에서 파일 수·합계 바이트·대표 USD 경로를 대조했습니다. 로컬 대표 USD {summary["usd_files_hashed"]}개를 재해싱했고 {summary["usd_hashes_match_csv_and_provenance"]}개가 대응표와 provenance의 SHA-256에 일치했습니다. OpenUSD로 {summary["usd_stages_opened"]}개를 열어 {summary["usd_stages_match_inventory"]}개의 강체, 충돌체, 질량, 재질 목록과 대응표가 일치함을 확인했습니다. 다운로드 패키지의 해시는 provenance에 기록된 값입니다.
- USD 단독 그룹은 {usd_only_label}입니다. 빈 물성 필드는 목록 범위에서 미확인이고 해당 그룹은 MuJoCo 경로 점검에서 제외했습니다.
- 예상 조건은 settle base, drop base·tilt30, incline base·yaw90의 시드 0~9입니다. `input/runs.txt`에서 필수 파일이 있는 경로는 {summary["snapshot_complete_paths"]:,}/{summary["expected_paths"]:,}개입니다. 시드 0은 시각·충돌 영상도 포함합니다. 대응 경로 CSV는 {diagnostics["mujoco_coverage_csv_rows"]:,}행이고 범위 밖 행은 {len(diagnostics["mujoco_coverage_unexpected_paths"])}개입니다. `input/results`에 필수 파일까지 있는 로컬 원본은 {summary["local_complete_paths"]}개입니다.
- 로컬 MuJoCo 요약·메타데이터는 원본과 sensitivity 보관본을 합쳐 {summary["raw_run_files_read"]}쌍을 읽었습니다. 고유 실행 ID는 {raw_distinct}개, 두 파일의 SHA-256이 같은 중복 ID는 {summary["raw_run_duplicate_copies"]}개, 내용이 다른 ID는 {summary["raw_run_conflicts"]}개입니다. {raw_audit_line}MuJoCo 에셋 해시는 실행 기록과 앞선 평가의 버전 내역에서 가져왔으며 MJCF 파일 자체의 재해싱은 아직 하지 못했습니다.
- 저장 목록의 중복 키는 USD {len(diagnostics["usd_snapshot"]["duplicate_keys"])}개, MuJoCo {len(diagnostics["mujoco_snapshot"]["duplicate_keys"])}개입니다. 0바이트 키는 USD {len(diagnostics["usd_snapshot"]["zero_byte_keys"])}개, MuJoCo {len(diagnostics["mujoco_snapshot"]["zero_byte_keys"])}개이고 실행 경로 오류가 있는 대응 에셋은 {flags["mujoco_coverage_issue"]}종입니다. 두 저장 목록은 12월 16일의 보관본입니다.

## 물성과 형상

- 질량은 kg으로 통일했습니다. 상대 오차 `{diagnostics["mass_relative_tolerance"]:g}` 이내를 일치로 집계했습니다. USD 몸체 질량은 스테이지의 kg 단위를 적용했고, MuJoCo 질량은 인덱스·provenance 및 로컬 원본이 있는 경우 summary·meta의 값을 대조했습니다. Palatial 추정 질량과 변환본 밀도 기반 질량은 각 출처를 보존합니다.
- USD 다중 강체는 {len(multi)}종({", ".join(multi) or "없음"})입니다. provenance의 바운딩박스 치수(mm)가 다른 에셋은 {len(shape_diff)}종({", ".join(shape_diff) or "없음"})입니다.{boxcutter_line} JSON의 USD 경계 상자는 작성된 충돌 메시의 월드 좌표 경계입니다. 시뮬레이터가 구성한 충돌 메시의 형상·관성·관절 동등성은 별도 확인 사항입니다.
- 물리 재질이 연결되지 않은 USD 충돌체가 있는 에셋은 {len(unbound)}종({", ".join(unbound) or "없음"})입니다. 미해결 USD 외부 참조는 {len(unresolved)}종의 `{", ".join(dependencies) or "없음"}`입니다. OpenUSD에서 미해결로 기록했고 Isaac Sim의 표면 표시 여부는 확인하지 않았습니다. USD 물리 재질 배열은 정마찰·동마찰·반발이고 MuJoCo 원본 배열은 미끄럼·비틀림·구름 마찰입니다. 유효한 접촉조건을 비교하려면 MuJoCo의 별도 접촉 파라미터와 엔진별 결합 방식도 확인해야 합니다.
- 실제 0은 해당 단위의 관측 수치로 둡니다. CSV 빈 칸과 JSON `null`은 미확인 수치이고 로컬 원본의 미기입과 무효 숫자는 각각 `empty`, `invalid` 상태를 둡니다. 적용 제외는 비교 범위와 접촉 상태로 표시합니다.

## 오늘 생산팀 제안 6종

| 제안 ID | 40종 대응표 | 질량 kg (USD / MuJoCo) | 결과 목록의 MuJoCo ID | JSON 질량 변형 XML 경로 |
|---|---|---:|---|---|
{chr(10).join(proposals)}

D00055와 D00192는 보관된 MuJoCo 결과 목록에서 확인했고 이번 USD 목록과 인덱스에서는 찾지 못했습니다. N00588과 N00996의 결과 ID는 `_sim` 변환본입니다. 인덱스에 적힌 JSON 질량용 XML은 대체 입력 경로이며 로컬에서 해당 XML이나 실행 결과는 확인하지 못했습니다.

## 로컬 근거

- [에셋 대조 결과 JSON](assets.json)
- [에셋 대조 결과 CSV](에셋_품질점검.csv)
- [12월 16일 대응표](../../2026-12-16_Isaac_Sim/에셋_대응표.csv)
- [12월 16일 MuJoCo 경로 점검표](../../2026-12-16_Isaac_Sim/MuJoCo_경로점검.csv)
- [USD 인덱스](../../2026-12-16_Isaac_Sim/input/usd/index.csv)
- [앞선 평가의 에셋 버전 내역](../../2026-12-16_평가분석/보고서/에셋_버전.csv)

""" + ("## 추가 대조 필요\n\n" + "\n".join(issues) + "\n" if issues else "")
