import pytest

from simasset_review.case_ranking import _matching_runs, _normal, _query_filters


@pytest.mark.parametrize(("queries", "expected"), [
    (("팀 불통과", "팀에서 탈락으로 결론 낸 물품"), {"team": "fail"}),
    (("팀 미확정", "아직 팀 결론을 못 낸 것"), {"team": "pending"}),
    (("개인 불통과 한 명 팀 통과", "딱 한 사람만 반대했는데 팀은 통과시킨 것"),
     {"personal": "one_fail", "team": "pass"}),
    (("F4 또는 F5", "들다가 실패했거나 운반 중 실패한 경우"), {"event": "f4|f5"}),
    (("최대 침투 20mm 초과", "낙하할 때 최대 침투 2cm 초과"),
     {"event": "peak20", "threshold": "20.0", "op": ">"}),
    (("D00048 F4", "병 모양 용기 들기 실패"), {"event": "f4"}),
    (("팀 불통과 D00048", "병 모양 용기는 팀에서 탈락 처리했나요?"), {"team": "fail"}),
    (("집기 성공 팀 불통과", "집기는 됐는데 팀에서 탈락시킨 것"), {"event": "success", "team": "fail"}),
    (("팀 불통과 중 팀 근거 영상이 집기 검사인 것", "팀이 집기 영상을 근거로 불통과한 물품"),
     {"team": "fail", "scope": "cited", "channel": "video", "test": "pick"}),
    (("팀 불통과 중 팀 근거 영상이 낙하 검사인 것", "팀이 낙하 영상을 근거로 불통과한 물품"),
     {"team": "fail", "scope": "cited", "channel": "video", "test": "drop"}),
    (("한 그리퍼만 집기 성공, 다른 한쪽은 건너뜀", "집게 하나는 들었고 나머지는 검사를 안 한 것"),
     {"event": "success_skip", "condition": "both"}),
    (("두 그리퍼 모두 집기 검사 건너뜀",),
     {"event": "skip", "condition": "both", "test": "pick"}),
    (("두 집게 다 검사하지 않은 물품",), {"event": "skip", "condition": "both"}),
    (("두 그리퍼 모두 집기 성공", "양쪽 집게가 모두 파지에 성공"),
     {"event": "success", "condition": "both"}),
    (("개인 불통과 2명 이상 팀 미확정", "두 명 이상이 반대했고 팀 미확정인 물건"),
     {"team": "pending", "personal": "fail", "min_fail": "2"}),
    (("F4가 한 번도 없는 에셋 중 집기 완료가 한 번 이상인 것", "완료된 파지 검사 중 어느 쪽에서도 F4가 없던 에셋"),
     {"event": "f4", "not_event": "true"}),
])
def test_question_variants_apply_equivalent_constraints(queries, expected):
    for query in queries:
        assert _query_filters(_normal(query), {}, set())[1] == expected


@pytest.mark.parametrize(("query", "expected"), [
    ("침하 검사 기록이 있는 개인 불통과 평가가 달린 에셋",
     {"scope": "history", "personal": "fail", "test": "settle"}),
    ("개인 불통과 의견에서 프로브 파일을 직접 인용한 경우",
     {"scope": "cited", "personal": "fail", "test": "probe"}),
    ("팀 불통과 판정에서 직접 인용된 낙하 30도 영상이 있는 에셋",
     {"scope": "cited", "team": "fail", "test": "drop", "condition": "tilt30", "channel": "video"}),
    ("팀이나 개인 의견 구분 없이 침하 검사 파일을 직접 인용한 물건",
     {"scope": "cited", "test": "settle"}),
    ("30도 기울인 낙하에서 최대 침투가 10mm 초과인 에셋",
     {"event": "peak20", "condition": "tilt30", "threshold": "10.0", "op": ">"}),
    ("개인 의견에서 프로브 파일을 직접 인용한 경우",
     {"scope": "cited", "subject": "personal", "test": "probe"}),
    ("팀 근거 충돌 형상 영상",
     {"scope": "cited", "subject": "team", "channel": "collision"}),
    ("팀의 빗면 검사 기록이 있는 경우", {"scope": "history", "test": "incline"}),
    ("개인 평가자가 회전 검사를 불통과 사유로 선택한 에셋",
     {"scope": "reason", "personal": "fail", "test": "spin"}),
    ("개인 불통과 2명 이상 4명 이하", {"personal": "fail", "min_fail": "2", "max_fail": "4"}),
    ("개인 불통과 0명", {"min_fail": "0", "max_fail": "0"}),
    ("neither gripper had F4", {"condition": "both", "event": "f4", "not_event": "true"}),
    ("F4와 F5가 한 번도 없는 물품", {"event": "f4|f5", "not_event": "true"}),
])
def test_scope_actor_bounds_and_negative_stages(query, expected):
    assert _query_filters(_normal(query), {}, set())[1] == expected


def test_history_override_drops_citation_channel_and_actor():
    result = _query_filters("팀 근거 영상이 낙하 검사인 것", {"scope": "history"}, set())
    assert result[0] == {"scope": "history", "test": "drop"}
    assert result[1] == {"test": "drop"}
    result = _query_filters("팀 근거 영상이 낙하 검사인 것", {}, {"scope"})
    assert result[0] == {"test": "drop"}
    assert _query_filters("팀 불통과", {"team": "pass"}, set()) == ({"team": "pass"}, {}, True)


@pytest.mark.parametrize(("query", "code"), [
    ("팀 통과 또는 팀 보류", "team_outcomes"),
    ("개인 불통과 3명 이상 2명 이하", "personal_counts"),
    ("F2 및 F4 또는 F5", "event_combination"),
])
def test_contradictory_or_unsupported_constraints_report_clarification(query, code):
    assert _query_filters(_normal(query), {}, set())[0]["clarify"] == code


def pick(run_id, gripper, *, status="completed", seed=1, common_hash="sha", code=None,
         simulator_version="mujoco-3.5", **fields):
    return {
        "run_id": run_id, "condition": gripper, "status": status, "seed": seed,
        "common_hash": common_hash, "test_type": "pick", "simulator_version": simulator_version,
        "metrics": {} if status != "completed" else {"success": int(code is None), "fail_code": code},
        **fields,
    }


def test_success_and_skip_must_be_distinct_grippers_in_the_same_group():
    passed = pick("ok", "rg6_160")
    skipped = pick("skip", "rhp12_106", status="skipped")
    options = {"event": "success_skip", "condition": "both"}
    assert _matching_runs([passed, skipped], options) == [passed, skipped]
    for changed in (
        {"condition": "rg6_160"}, {"seed": 2}, {"simulator_version": "other"},
        {"common_hash": "other"}, {"status": "failed"}, {"asset_sha256": "another"},
        {"round_id": "another"},
    ):
        assert _matching_runs([passed, skipped | changed], options) is None


def test_absence_rejects_counterexample_even_when_other_pick_runs_would_match():
    passed = pick("ok", "rg6_160")
    skipped = pick("skip", "rhp12_106", status="skipped")
    unrelated_failure = pick("f5", "rhp12_106", code="F5")
    counterexample = pick("f4", "rhp12_106", seed=2, code="F4")
    options = {"event": "f4", "not_event": "true"}
    assert _matching_runs([skipped], options) is None
    assert _matching_runs([passed, unrelated_failure, skipped], options) == [passed, unrelated_failure]
    assert _matching_runs([passed, unrelated_failure, counterexample], options) is None
    assert _matching_runs([passed, counterexample], options | {"condition": "rg6_160"}) == [passed]


@pytest.mark.parametrize(("query", "expected"), [
    ("D00128은 팀에서 합격으로 확정됐어?", {"team": "pass"}),
    ("팀 불합격", {"team": "fail"}),
    ("집기에서 F1과 F6 중 하나라도 나왔던 에셋", {"event": "f1|f6"}),
    ("F1과 F6 모두", {"event": "f1+f6"}),
])
def test_decision_synonyms_and_trailing_qualifiers(query, expected):
    assert _query_filters(_normal(query), {}, set())[1] == expected
