import pytest

from simasset_review.case_ranking import search


def make_run(run_id, test, condition, metrics, *, status="completed", units=None, seed=0, artifacts=()):
    return {
        "run_id": run_id,
        "test_type": test,
        "condition": condition,
        "status": status,
        "metrics": metrics,
        "units": units or {},
        "seed": seed,
        "common_hash": "example",
        "artifacts": artifacts,
    }


def make_row(row_id, asset, runs=(), *, opinions=(), team=None):
    return {
        "id": row_id,
        "s": {"asset": asset, "runs": runs, "opinions": opinions},
        "team": team,
    }


def review(reviewer, outcome, memo="", points=()):
    return {"reviewer_id": reviewer, "outcome": outcome, "memo": memo, "evidence_points": points}


def picks(row_id, condition, code, **kwargs):
    return make_run(row_id, "pick", condition, {"success": int(code is None), "fail_code": code}, **kwargs)


def ids(result):
    return [match["id"] for match in result["results"]]


def test_both_grippers_requires_matching_event_in_each_gripper_at_same_seed():
    rows = [
        make_row("both", "bowl", [picks("left", "rg6_160", "F4"), picks("right", "rhp12_106", "F4")]),
        make_row("old_seeds", "tray", [
            picks("zero", "rg6_160", "F4"), picks("one", "rhp12_106", "F4", seed=1),
        ]),
        make_row("mixed", "cup", [picks("f4", "rg6_160", "F4"), picks("f5", "rhp12_106", "F5")]),
        make_row("skipped", "flower-pot", [picks("skip", "rg6_160", "F4", status="skipped")]),
    ]
    result = search(rows, "두 집게 모두 F4", {})
    assert ids(result) == ["both"]
    assert result["results"][0]["run_ids"] == ["left", "right"]
    assert result["inferred"] == {"condition": "both", "event": "f4"}
    assert ids(search(rows, "", {"condition": "rg6", "event": "f4"})) == ["both", "mixed", "old_seeds"]
    assert ids(search(rows, "", {"event": "skip"})) == ["skipped"]


@pytest.mark.parametrize(("test", "event", "base", "metrics", "key", "unit"), [
    ("drop", "peak20", 0.02, {}, "peak_pen", "m"),
    ("spin", "turn90", 90, {"expected_stable": 1}, "axis_dev_max_deg", "°"),
])
def test_numeric_limits_use_declared_units_and_exclude_missing(test, event, base, metrics, key, unit):
    rows = [
        make_row(str(i), f"asset-{i}", [
            make_run(str(i), test, "base", metrics | {key: value}, units={key: declared}),
        ])
        for i, (value, declared) in enumerate([
            (base * 2, unit), (base, unit), (base / 2, unit), (None, unit), (base * 2, ""),
        ])
    ]
    assert ids(search(rows, "", {"event": event})) == ["0"]
    assert ids(search(rows, "", {"event": event, "op": ">="})) == ["0", "1"]
    assert ids(search(rows, "", {"event": event, "op": "<=", "threshold": "0"})) == []
    assert ids(search(rows, "", {"event": event, "threshold": "nan"})) == []


def test_incline_mode_mismatch_is_separate_from_missing_friction():
    rows = [
        make_row("mismatch", "incline-example", [
            make_run("mismatch", "incline", "base", {"mode_match": 0, "mu_k_eff": 0}),
        ]),
        make_row("missing", "incline-other", [
            make_run("missing", "incline", "base", {"mode_match": 1, "mu_k_eff": None}),
        ]),
    ]
    assert ids(search(rows, "", {"event": "mismatch"})) == ["mismatch"]
    assert ids(search(rows, "", {"event": "mu_missing"})) == ["missing"]


def test_probe_transition_requires_completed_pair_on_the_same_variant():
    single = make_run("single", "probe", "single_hull", {"probe_pass": 0})
    multi = make_run("multi", "probe", "decomposed", {"probe_pass": 1})
    rows = [
        make_row("single", "tray", [single]),
        make_row("multi", "pot", [multi]),
        make_row("both", "cup", [single, multi]),
        make_row("missing", "vase", [single, multi | {"status": "skipped"}]),
    ]
    assert ids(search(rows, "", {"event": "probe_split"})) == ["both"]
    assert ids(search(rows, "홈을 볼록 분해하면 공이 들어가나요", {})) == ["both"]


def test_team_status_and_single_person_failure_are_independent():
    rows = [
        make_row("team_pass", "stone", opinions=[review("a", "fail"), review("b", "inconclusive")],
                 team={"outcome": "pass"}),
        make_row("personal_only", "wood", opinions=[review("c", "fail")]),
        make_row("two_people", "clay", opinions=[review("a", "fail"), review("b", "fail")],
                 team={"outcome": "pass"}),
    ]
    result = search(rows, "", {"team": "pass", "personal": "one_fail"})
    assert ids(result) == ["team_pass"]
    assert result["results"][0]["team_match"]
    assert result["results"][0]["reviewers"] == ["a"]
    assert ids(search(rows, "", {"team": "pending"})) == ["personal_only"]


def test_evidence_filters_require_matching_run_channel_and_same_opinion():
    collision = {"artifact_id": "collision", "filename": "clip_collision.mp4", "artifact_type": "video"}
    visual = {"artifact_id": "visual", "filename": "clip_visual.mp4", "artifact_type": "video"}
    first = make_run("first", "pick", "rg6_160", {}, artifacts=[collision])
    second = make_run("second", "pick", "rhp12_106", {}, artifacts=[collision, visual])
    points = [
        {"run_id": "first", "artifact_id": "collision", "seconds": 5},
        {"run_id": "second", "artifact_id": "collision", "seconds": 0},
        {"run_id": "second", "artifact_id": "visual", "seconds": None},
    ]
    row = make_row("example", "model_d12345-bottle_sim", [first, second], opinions=[
        review("first_person", "fail", points=[points[0], points[2]]),
        review("second_person", "pass", points=[points[1]]),
        review("third_person", "pass"),
        review("stale_person", "fail", points=[{"run_id": "second", "artifact_id": "missing", "seconds": 5}]),
    ])
    filters = {"condition": "rhp12", "channel": "collision", "evidence": "timed"}
    result = search([row], "D12345", filters)
    assert ids(result) == ["example"]
    assert result["results"][0]["reviewers"] == ["second_person"]
    assert result["results"][0]["run_ids"] == ["second"]
    assert ids(search([row], "D12345", filters | {"personal": "fail"})) == []
    assert ids(search([row], "D12345", filters | {"channel": "visual"})) == []
    assert ids(search([row], "D12345", {"reviewer": "third_person", "evidence": "none"})) == ["example"]


def test_exact_query_constraints_apply_before_combining_semantic_results():
    rows = [
        make_row("example", "model_d12345-bottle_sim", opinions=[review("a", "fail", "그립 실패")]),
        make_row("other", "model_d54321-bottle_sim", opinions=[review("b", "fail", "같은 병 모양")],
                 team={"outcome": "fail", "details": {"memo": "질량 때문에 불통과"}}),
    ]
    semantic = {("other", "b"): 0.99, ("example", "a"): 0.9}
    assert ids(search(rows, "D12345", {}, semantic)) == ["example"]
    assert ids(search(rows, "팀에서 불통과로 확정한 D12345", {}, semantic)) == []
    assert ids(search(rows, "D54321 Isaac Sim 파지", {}, semantic)) == []
    result = search(rows, "팀 불통과 D12345", {"team": ""}, semantic)
    assert ids(result) == ["example"]
    assert result["inferred"] == {}


def test_search_does_not_up_rank_denials_as_positive_observations():
    rows = [
        make_row("actual", "cup", opinions=[review("a", "fail", "미끄러짐")]),
        make_row("denial", "bowl", opinions=[review("b", "pass", "미끄러지지 않았다.")]),
    ]
    assert ids(search(rows, "미끄러짐", {}, {("denial", "b"): 0.98})) == ["actual"]
    result = search(rows, "미끄러지지 않았어요", {})
    assert ids(result) == ["denial"]
    assert result["results"][0]["snippet"] == "미끄러지지 않았다."


def test_semantic_can_find_paraphrase_but_does_not_fill_unrelated_results():
    rows = [
        make_row("high", "cup", opinions=[review("a", "fail", "플라스틱 표면을 재현하지 못함")]),
        make_row("low", "bowl", opinions=[review("b", "pass", "바닥에서 전도")]),
        make_row("hidden", "bottle"),
    ]
    semantic = {("high", "a"): 0.75, ("low", "b"): 0.36, ("hidden", "c"): 0.99}
    result = search(rows, "glaze looks wrong", {}, semantic)
    assert ids(result) == []
    assert [row["id"] for row in result["related"]] == ["high"]
    assert not search(rows, "cup", {}, semantic)["related"]
    assert ids(search(rows, "glaze looks wrong", {})) == []


def test_timed_filter_excludes_known_out_of_range_video_with_original_point_preserved():
    artifact = {
        "artifact_id": "video", "filename": "clip_visual.mp4", "artifact_type": "video", "duration": 4.966667,
    }
    run = make_run("run", "pick", "rg6_160", {}, artifacts=[artifact])
    point = {"run_id": "run", "artifact_id": "video", "seconds": 4.967}
    row = make_row("case", "cup", [run], opinions=[review("a", "pass", points=[point])])
    assert ids(search([row], "", {"evidence": "any"})) == ["case"]
    assert ids(search([row], "", {"evidence": "timed"})) == []
    assert point["seconds"] == 4.967


def test_result_excerpt_identifies_team_separately_from_individual_match():
    row = make_row("case", "rack", [picks("pick", "rg6_160", None)],
                   opinions=[review("a", "fail", "집기 이후 미끄러짐")],
                   team={"outcome": "fail", "details": {"memo": "바닥면과 미끄러짐 발생"}})
    result = search([row], "집기 검사 성공했지만 바닥에서 밀린 물건", {})
    assert result["inferred"]["event"] == "success"
    assert result["results"][0]["snippet_source"] == "@team"
    assert result["results"][0]["reviewers"] == ["a"]


def test_positive_stage_overrides_the_stage_explicitly_excluded_in_query():
    rows = [
        make_row("f3", "bowl", [picks("f3", "rg6_160", "F3")]),
        make_row("f4", "pot", [picks("f4", "rg6_160", "F4")]),
        make_row("f5", "jar", [picks("f5", "rg6_160", "F5")]),
    ]
    assert ids(search(rows, "RG6에서 F3가 아닌 F4", {})) == ["f4"]


def test_two_grippers_unable_to_lift_and_team_fail_query_intersects_both():
    rows = [
        make_row("expected", "bowl", [picks("a", "rg6_160", "F4"), picks("b", "rhp12_106", "F4")],
                 team={"outcome": "fail"}),
        make_row("wrong_phase", "shelf", [picks("c", "rg6_160", "F5"), picks("d", "rhp12_106", "F5")],
                 team={"outcome": "fail"}),
        make_row("different_decision", "pot", [picks("e", "rg6_160", "F4"), picks("f", "rhp12_106", "F4")]),
    ]
    result = search(rows, "두 집게로 다 못 들어 올렸는데, 팀에서 불통과로 결정한 건 어떤 거였죠?", {})
    assert ids(result) == ["expected"]
    assert result["inferred"] == {"condition": "both", "event": "f4", "team": "fail"}


def test_numeric_asset_id_is_exact():
    target = make_row("target", "palatial_000076-tool-6e1b51_sim")
    nearby = make_row("other", "palatial_000075-tool-56c1ad_sim",
                      opinions=[review("a", "pass", "000076과 비슷했습니다.")])
    assert ids(search([nearby, target], "000076", {}, {("other", "a"): 0.9})) == ["target"]


def test_natural_both_gripper_failures_exclude_skipped_and_allow_different_failure_stages():
    rows = [
        make_row("two_failed", "cup", [picks("a", "rg6_160", "F3"), picks("b", "rhp12_106", "F4")]),
        make_row("one_failed", "pot", [picks("c", "rg6_160", None), picks("d", "rhp12_106", "F3")]),
        make_row("one_skipped", "bowl", [
            picks("e", "rg6_160", "F4"), picks("f", "rhp12_106", "F3", status="skipped"),
        ]),
        make_row("two_succeeded", "jar", [picks("g", "rg6_160", None), picks("h", "rhp12_106", None)]),
    ]
    assert ids(search(rows, "두 그리퍼에서 모두 실패한 사례", {})) == ["two_failed"]
    assert ids(search(rows, "두 그리퍼에서 모두 실패하지 않았다", {})) == ["two_succeeded"]


def test_natural_pick_success_can_intersect_an_independent_failed_team_decision():
    rows = [
        make_row("team_only", "cup", [picks("a", "rg6_160", "F4")], team={"outcome": "fail"}),
        make_row("both", "pot", [picks("b", "rg6_160", None)], team={"outcome": "fail"}),
        make_row("pick_only", "bowl", [picks("c", "rg6_160", None)], team={"outcome": "pass"}),
    ]
    assert ids(search(rows, "시뮬레이션에서는 잡기에 성공했는데 팀은 불통과", {})) == ["both"]
    assert ids(search(rows, "team rejected", {})) == ["both", "team_only"]
    assert ids(search(rows, "team did not reject", {})) == ["pick_only"]


def test_natural_one_reviewer_failure_combines_with_team_rejection():
    rows = [
        make_row("two", "cup", opinions=[review("a", "fail"), review("b", "fail")],
                 team={"outcome": "fail"}),
        make_row("one", "pot", opinions=[review("a", "fail"), review("b", "pass")],
                 team={"outcome": "fail"}),
        make_row("personal_only", "bowl", opinions=[review("a", "fail"), review("b", "pass")],
                 team={"outcome": "pass"}),
    ]
    assert ids(search(rows, "평가자 한 명만 불통과했는데 팀에서도 불통과한 사례", {})) == ["one"]


def test_generic_text_overlap_does_not_answer_specific_unsupported_query():
    row = make_row("case", "fork", opinions=[
        review("a", "pass", "플라스틱 표면과 바닥 충돌이 관찰되는 현상"),
    ])
    assert ids(search([row], "드론 프로펠러가 재조립되는 현상", {})) == []
    assert ids(search([row], "플라스틱 드론 프로펠러가 충돌 후 재조립됐나요", {})) == []


def test_exact_korean_display_name_restores_only_that_asset_with_filters_still_applied():
    named = make_row("target", "libero_bowl_sim", team={"outcome": "fail"})
    named["s"]["display_name_ko"] = "빨간 그릇"
    other = make_row("other", "palatial_red_basket",
                     opinions=[review("a", "pass", "빨간 그릇을 담는 바구니")], team={"outcome": "pass"})
    assert ids(search([named, other], "빨간 그릇", {}, {("other", "a"): 0.99})) == ["target"]
    assert ids(search([named, other], "빨간 그릇", {"team": "pass"})) == []


def test_full_file_name_and_display_name_constrain_other_conditions():
    a = make_row("white", "libero_white_bowl_sim", [picks("a", "rg6_160", "F4")])
    a["s"]["display_name_ko"] = "흰 그릇"
    b = make_row("red", "libero_red_bowl_sim", [picks("b", "rg6_160", "F4")])
    b["s"]["display_name_ko"] = "그릇"
    assert ids(search([a, b], "libero_white_bowl_sim", {})) == ["white"]
    assert ids(search([a, b], "white_bowl F4", {})) == ["white"]
    assert ids(search([a, b], "흰 그릇에서 F4", {})) == ["white"]
    assert ids(search([a, b], "흰 그릇 F5", {})) == []
    assert "white" in ids(search([a, b], "그릇 안에", {}))


def test_multi_stage_or_and_exclusion_share_the_same_run_constraints():
    rows = [
        make_row("lift", "pot", [picks("l", "rg6_160", "F4")]),
        make_row("both", "bowl", [picks("a", "rg6_160", "F4"), picks("b", "rhp12_106", "F5")]),
        make_row("carry", "jar", [picks("c", "rhp12_106", "F5")]),
    ]
    for query in ["F4 또는 F5", "F4 or F5", "F4/F5"]:
        assert set(ids(search(rows, query, {}))) == {"lift", "carry", "both"}
    assert ids(search(rows, "F4 및 F5", {})) == ["both"]
    # A mixed exclusion cannot silently become the positive F5 filter.
    mixed = search(rows, "F4를 제외하고 F5", {})
    assert mixed["clarification"] and not mixed["results"]
    assert set(ids(search(rows, "RG6나 RHP12에서 F4", {}))) == {"lift", "both"}
    rows[1]["s"]["runs"][1]["common_hash"] = "other"
    assert not ids(search(rows, "F4 and F5", {}))


def test_missing_team_decisions_and_drop_thresholds():
    above = make_run("a", "drop", "base", {"peak_pen": 0.021}, units={"peak_pen": "m"})
    at = make_run("b", "drop", "base", {"peak_pen": 0.02}, units={"peak_pen": "m"})
    rows = [make_row("pending", "pot", [above]),
            make_row("pass", "bowl", [at], team={"outcome": "pass"})]
    assert ids(search(rows, "팀 판정이 아직 안 난 것", {})) == ["pending"]
    assert ids(search(rows, "낙하 검사 20mm 초과", {})) == ["pending"]
    assert len(ids(search(rows, "낙하 검사 2cm 이상", {}))) == 2
