"""Join public opinions to their own reasons and frozen files, before text ranking."""

from collections import Counter
from dataclasses import dataclass

from .case_constraints import COUNTS, OUTCOMES


@dataclass
class EvidenceMatch:
    sources: list
    reason_runs: dict
    team_tests: list
    outcomes: dict
    missing: int
    voters: dict

    def describe(self, reviewers, points):
        total = sum(self.outcomes.values())
        return {
            "opinions": {
                "total": total, "matched": len(reviewers), "other": total - len(reviewers),
                "outcomes": self.outcomes, "missing": self.missing,
            },
            "team_cited_tests": self.team_tests,
            "reason_reviewers": sorted(key for key in reviewers if self.reason_runs.get(key)),
            "cited_reviewers": sorted({key for key, _ in points if key != "@team"}),
            "cited_artifact_ids": sorted({point["artifact_id"] for _, point in points}),
        }


def match_evidence(row, matched_runs, options, matching_point):
    """Team is an asset filter. For personal searches each predicate has to hold on the same opinion."""
    summary, team = row["s"], row.get("team")
    opinions = summary.get("opinions") or []
    personal, reviewer = options.get("personal"), options.get("reviewer")
    scope = options.get("scope", "history")
    needs_file = scope == "cited" or options.get("channel") or options.get("evidence")
    no_files = options.get("evidence") == "none"
    personal_only = bool(personal or reviewer or scope == "reason" or options.get("subject") == "personal")
    team_only = bool(options.get("subject") == "team" or (options.get("team") and needs_file and not personal_only))

    runs = {r["run_id"]: r for r in summary.get("runs") or []}
    allowed = {r["run_id"] for r in matched_runs} if matched_runs else set(runs)
    files = {(rid, f["artifact_id"]): f for rid, run in runs.items() for f in run.get("artifacts", [])}
    # Structured reasons are stored at test:condition granularity, never at a guessed video time.
    reasons = {}
    missing = 0
    team_tests = set()
    sources = []
    voters = {outcome: set() for outcome in OUTCOMES}
    outcomes = Counter()

    def matching_files(points, run_ids, is_team=False):
        nonlocal missing
        hits = []
        for point in points:
            rid = point.get("run_id")
            file = files.get((rid, point.get("artifact_id")))
            if file is None:
                missing += 1
                continue
            if is_team:
                team_tests.add(runs[rid]["test_type"])
            if rid in run_ids and matching_point(point, file, options):
                hits.append((point, file))
        return hits

    for opinion in opinions:
        key = opinion["reviewer_id"]
        outcome = opinion.get("outcome")
        outcomes[outcome] += 1
        selected = opinion.get("reasons") or []
        reasons[key] = {rid for rid in allowed
                        if f"{runs[rid]['test_type']}:{runs[rid]['condition']}" in selected}
        targets = reasons[key] if scope == "reason" else allowed
        hits = matching_files(opinion.get("evidence_points") or [], targets)
        if scope == "reason" and not targets:
            continue
        if needs_file and bool(hits) == no_files:
            if no_files and not personal_only and not team_only:
                return None
            continue
        # Count distinct people within the requested scope, independently of which reviewer is open.
        if outcome in voters:
            voters[outcome].add(key)
        if team_only or (reviewer and key != reviewer):
            continue
        if personal and outcome != ("fail" if personal == "one_fail" else personal):
            continue
        sources.append((key, opinion.get("memo") or "", hits))

    if personal == "one_fail" and len(voters["fail"]) != 1:
        return None
    for field in COUNTS & options.keys():
        side, outcome = field.split("_")
        size, bound = len(voters[outcome]), int(options[field])
        if (side == "min" and size < bound) or (side == "max" and size > bound):
            return None
    if team:
        details = team.get("details") or {}
        hits = matching_files(details.get("evidence") or [], allowed, is_team=True)
        if not personal_only:
            if no_files and hits:
                return None
            if not needs_file or bool(hits) != no_files:
                sources.append(("@team", details.get("memo") or "", hits))
    if not sources and (personal_only or team_only or (needs_file and not no_files)):
        return None
    return EvidenceMatch(sources, reasons, sorted(team_tests), dict(outcomes), missing, voters)
