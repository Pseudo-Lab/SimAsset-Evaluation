"""Synthetic cases. No personal data, remote API or persistent DB."""
import pytest

from simasset_review.case_api import SearchRequest
from simasset_review.case_ranking import search
from test_case_ranking import ids, make_row, make_run, picks, review


def clip(key):
    return {"artifact_type": "video", "artifact_id": key, "filename": "clip_visual.mp4"}


def point(key):
    return {"run_id": key, "artifact_id": key, "seconds": 0}


def sample():
    runs = [make_run(key, test, cond, {}, artifacts=[clip(key)])
            for key, test, cond in (("a", "drop", "base"), ("b", "drop", "tilt30"), ("c", "spin", "geom_axis_min"))]
    return make_row("example", "d12345", runs, opinions=[
        review("reason", "fail", "first", [point("b")]) | {"reasons": ["drop:base"]},
        review("author", "pass", "second", [point("a")]),
        review("dissent", "fail", "third", [point("c")]),
        review("other", "inconclusive", "fourth"),
    ], team={"outcome": "fail", "details": {"memo": "team note", "evidence": [point("c")]}})


def test_history_is_not_a_direct_citation_and_fallback_cannot_fill_it():
    row = sample()
    filters = {"test": "drop", "team": "fail"}
    hit, = search([row], "", filters)["results"]
    assert hit["team_cited_tests"] == ["spin"]
    assert hit["cited_artifact_ids"] == []
    assert hit["run_ids"] == ["a", "b"]
    related = {(row["id"], "author"): 0.999, (row["id"], "@team"): 1}
    for term in ["", "team note"]:
        found = search([row], term, filters | {"scope": "cited"}, related)
        assert not found["results"] and not found["related"]
    team, = search([row], "", filters | {"test": "spin", "scope": "cited"})["results"]
    assert team["cited_artifact_ids"] == ["c"] and team["snippet_source"] == "@team"
    assert team["reviewers"] == []


def test_reason_binds_to_same_author_and_condition_but_all_outcomes_remain_visible():
    row = sample()
    args = {"test": "drop", "scope": "reason", "personal": "fail"}
    hit, = search([row], "", args)["results"]
    assert hit["reviewers"] == hit["reason_reviewers"] == ["reason"]
    assert hit["cited_reviewers"] == [] and hit["run_ids"] == ["a"]
    assert hit["opinions"] == {"total": 4, "matched": 1, "other": 3, "missing": 0,
                               "outcomes": {"pass": 1, "inconclusive": 1, "fail": 2}}
    assert not ids(search([row], "", args | {"channel": "video"}))
    assert not ids(search([row], "", args | {"reviewer": "author"}))
    assert not ids(search([row], "", args | {"condition": "tilt30"}))
    cited, = search([row], "", args | {"scope": "cited"})["results"]
    assert cited["cited_reviewers"] == ["reason"] and cited["run_ids"] == ["b"]
    assert cited["cited_artifact_ids"] == ["b"]


def test_full_outcomes_survive_different_search_scopes_and_match_ranks():
    row = sample()
    row["s"]["opinions"][3]["evidence_points"] = [point("stale")]
    for filters in [{"team": "fail"}, {"scope": "cited", "test": "spin"},
                    {"reviewer": "author"}, {"min_fail": "2", "min_pass": "1"}]:
        hit, = search([row], "D12345", filters)["results"]
        ledger = hit["opinions"]
        assert ledger["total"] == ledger["other"] + ledger["matched"] == 4
        assert ledger["missing"] == 1
        assert ledger["outcomes"]["fail"] == 2
        assert "stale" not in hit["cited_artifact_ids"]


def test_team_outcome_is_not_inferred_by_majority_or_text_matches():
    a = sample()
    b = make_row("pending", "d00001", opinions=a["s"]["opinions"])
    c = make_row("pass", "d00002", opinions=a["s"]["opinions"], team={"outcome": "pass"})
    result = search([a, b, c], "D00001 팀 불통과", {})
    assert result["named_team_outcome"] == "pending" and not ids(result)
    assert "named_team_outcome" not in search([a, c], "D00001 팀 불통과", {})
    assert ids(search([a, b, c], "개인 통과와 불통과가 모두 있고 팀 통과", {})) == ["pass"]
    assert ids(search([a, b, c], "팀 미확정", {"team": "pass"})) == ["pass"]


def test_per_gripper_constraints_keep_skip_unknown_and_different_seeds_separate():
    left = picks("l", "rg6_160", "F4")
    right = picks("r", "rhp12_106", "F2")
    variants = [make_row(str(i), "object", [left, right | override]) for i, override in enumerate([
        {}, {"seed": 1}, {"common_hash": "new"}, {"status": "skipped"}, {"status": "error"},
        {"metrics": {}}, {"simulator_version": "other"}, {"metrics": {"success": 0, "fail_code": "F4"}},
    ])]
    q = "RG6에서 F4가 있고 RHP12에서 F4가 없었던 경우"
    result = search(variants, q, {})
    assert ids(result) == ["0"]
    assert result["results"][0]["run_ids"] == ["l", "r"]
    assert ids(search(variants, q, {"rhp12_event": "skip"})) == ["3"]
    assert ids(search(variants, "RHP12 실패 RG6 성공", {})) == []


def test_counts_are_distinct_people_and_not_the_number_of_reasons_or_citations():
    row = sample()
    assert ids(search([row], "", {"min_fail": "2", "max_pass": "1"})) == ["example"]
    assert not ids(search([row], "", {"scope": "reason", "test": "drop", "min_fail": "2"}))
    assert not ids(search([row], "개인 통과 2명 이상", {}))
    assert ids(search([row], "개인 통과 1명 이상", {})) == ["example"]
    assert ids(search([row], "", {"max_inconclusive": "0"})) == []
    assert ids(search([row], "", {"personal": "one_fail"})) == []


@pytest.mark.parametrize("filters", [
    {"min_fail": "three"}, {"min_pass": "4", "max_pass": "2"},
    {"scope": "cited", "evidence": "none"}, {"scope": "reason"},
    {"event": "peak20", "threshold": "NaN"}, {"rg6_event": "success", "test": "spin"},
])
def test_incompatible_filters_require_a_correction_in_both_languages(filters):
    result = search([sample()], "", filters)
    assert result["clarification"] and result["clarification_en"]
    assert not result["results"] and not result["related"]


def test_client_can_remove_or_replace_scope_without_stale_inferred_video():
    rows = [sample()]
    q = "팀 불통과 중 팀 근거 영상이 낙하 검사인 것"
    assert ids(search(rows, q, {})) == []
    for scope in ("", "history"):
        result = search(rows, q, {"scope": scope})
        assert ids(result) == ["example"]
        assert "channel" not in result["inferred"]
    for bad in ({"scope": "made-up"}, {"rg6_event": "invented"}, {"subject": "who"}):
        with pytest.raises(ValueError):
            SearchRequest(filters=bad)


@pytest.mark.parametrize("query", [
    "RG6는 집기 성공하지 않았고 RHP12는 완료된 에셋",
    "RG6는 집기 성공이고 RHP12는 완료되지 않은 에셋",
    "RG6는 집기 실패하지 않았고 RHP12는 집기에 성공한 에셋",
    "RHP12가 집기에 성공하지 않은 에셋",
    "F4가 있었고 F5는 아닌 집기 사례",
    "F4를 제외하고 F5가 나온 집기 사례",
])
def test_unsupported_negation_never_returns_opposite_results(query):
    response = search([sample()], query, {})
    assert response["clarification"] and not response["results"]


def test_thumbnail_only_uses_the_matching_citation():
    from simasset_review.case_source import Export

    source = Export.__new__(Export)
    source.thumbnails = {("example", key): None for key in "abc"}
    row = sample()
    hit, = search([row], "", {"team": "fail", "scope": "cited"})["results"]
    assert source.thumbnail(row, hit).endswith("/c")
    del source.thumbnails["example", "c"]
    assert source.thumbnail(row, hit) is None
    assert source.thumbnail(row, hit | {"cited_artifact_ids": []}) is None
