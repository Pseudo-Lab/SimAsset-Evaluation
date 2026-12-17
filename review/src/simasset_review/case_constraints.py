"""Explicit per-gripper events and per-outcome headcounts for case search."""

import re

OUTCOMES = {"pass": "통과", "inconclusive": "보류", "fail": "불통과"}
COUNTS = {f"{side}_{outcome}" for outcome in OUTCOMES for side in ("min", "max")}
ARMS = {"rg6_event": "rg6_160", "rhp12_event": "rhp12_106"}
ARM_EVENTS = {"completed", "skip", "success", "pick_fail"} | {
    prefix + str(i) for prefix in ("f", "not_f") for i in range(1, 7)
}
ARM_NAME = re.compile(r"(?<![a-z0-9])(rg6|rhp12)(?:_160|_106)?(?![a-z0-9])")
OUTCOME_WORD = re.compile(r"불통과|통과|보류")
PERSON = re.compile(r"개인|평가자|리뷰어")
COUNTER = re.compile(r"(최소|최대|적어도)?\s*(\d{1,6}|하나|한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s*(명|건|사람|개)?\s*(이상|이하|초과|미만|만)?")
COUNT_WORDS = {"하나": 1, "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6,
               "일곱": 7, "여덟": 8, "아홉": 9, "열": 10}


NEGATED_PICK = re.compile(
    r"(?:(?:성공|실패|완료|건너뛰|건너뛴|미실시)(?:하|되)?지\s*(?:않|못)|"
    r"(?:성공|실패|완료|건너뜀|미실시)(?:이|가|은|는|을|를)?\s*(?:아닌|아니|제외|없)|"
    r"(?:안|못)\s*(?:성공|실패|완료|건너뛰)|"
    r"\b(?:not|never|without)\s+(?:succe\w*|fail\w*|complet\w*|skip\w*)\b)"
)


def _arm_event(clause):
    codes = list(re.finditer(r"(?<![a-z0-9])f[1-6](?![a-z0-9])", clause))
    if len(codes) == 1:
        code = codes[0]
        negated = re.search(r"없|제외|아닌|않|without|never", clause[code.end():]) or re.search(
            r"(?:no|not|without)\s*$", clause[:code.start()])
        return ("not_" if negated else "") + code.group()
    if codes:
        return None
    for event, pattern in (
        ("skip", r"건너|미실시|skip|검사(?:를)?\s*안\s*한"),
        ("success", r"성공|succeed|success"),
        ("pick_fail", r"실패|fail"),
        ("completed", r"완료|completed"),
    ):
        if re.search(pattern, clause):
            return event
    return None


def arm_constraints(query):
    arms = list(ARM_NAME.finditer(query))
    if NEGATED_PICK.search(query):
        return {}
    if len(arms) != 2 or arms[0][1] == arms[1][1]:
        return {}
    left, right = arms
    first = query[left.end():right.start()]
    a, b = _arm_event(first), _arm_event(query[right.end():])
    if not (a and b):
        return {}
    if re.search(r"또는|아니면|혹은|거나|\bor\b", first):
        return {"clarify": "gripper_conditions"}
    return {left[1] + "_event": a, right[1] + "_event": b}


def arm_runs(groups, options, run_event):
    """Do not complete a pair from another seed, protocol or engine."""
    needed = {arm: options[key] for key, arm in ARMS.items() if key in options}
    found = []
    for same_version in groups:
        group = {}
        for run in same_version:
            if run["test_type"] == "pick":
                group.setdefault(run["condition"], []).append(run)
        hits = []
        for arm, event in needed.items():
            choices = group.get(arm, [])
            if event.startswith("not_"):
                stage = event.removeprefix("not_")
                if any(run_event(r, stage, None, None) for r in choices):
                    break
                matches = [r for r in choices if r.get("status") == "completed"
                           and (r.get("metrics") or {}).get("success") in (0, 1)
                           and r["metrics"].get("fail_code") != "F0"]
            else:
                matches = [r for r in choices if run_event(r, event, None, None)]
            if not matches:
                break
            hits.extend(matches)
        else:
            found.extend(hits)
    return found or None


def opinion_constraints(query):
    """Bind each headcount to a personal outcome. Never count a team's decision as a vote."""
    person = PERSON.search(query)
    if not person:
        return {}
    clause = query[person.end():].partition("팀")[0]
    votes = list(OUTCOME_WORD.finditer(clause))
    if not votes:
        return {}
    if len(votes) == 1 and votes[0].group() == "불통과":
        return {}  # Simple failure counts are handled by the ordinary query parser.
    bounds = {}
    for index, vote in enumerate(votes):
        end = votes[index + 1].start() if index + 1 < len(votes) else len(clause)
        tail = clause[vote.end():end]
        key = next(k for k, word in OUTCOMES.items() if word == vote.group())
        count = next((m for m in COUNTER.finditer(tail) if m[3] or m[1] or m[4]), None)
        if len(votes) == 1 and not count:
            return {}
        if re.search(r"또는|혹은|거나", tail):
            return {"clarify": "personal_counts"}
        if re.search(r"없|0\s*명", tail):
            bounds["max_" + key] = "0"
        elif count:
            prefix, number, _, suffix = count.groups()
            n = int(number) if number.isdigit() else COUNT_WORDS[number]
            if prefix != "최대" and suffix not in ("이하", "미만"):
                bounds["min_" + key] = str(n + (suffix == "초과"))
            if prefix not in ("최소", "적어도") and suffix not in ("이상", "초과"):
                bounds["max_" + key] = str(n - (suffix == "미만"))
        else:
            bounds["min_" + key] = "1"
    return bounds


def apply_constraints(query, explicit, suppressed, options, inferred):
    for extra, replace, conflict in (
        (arm_constraints(query), {"condition", "event", "not_event"}, "gripper_conditions"),
        (opinion_constraints(query), COUNTS | {"personal"}, "personal_counts"),
    ):
        if not extra:
            continue
        if options.get("clarify") == conflict or (
                "event" in replace and options.get("clarify") == "event_combination"):
            options.pop("clarify")
        for field in replace - explicit.keys():
            inferred.pop(field, None)
            options.pop(field, None)
        if explicit.keys() & (replace - COUNTS):
            continue
        for field, value in extra.items():
            if field not in suppressed and field not in explicit:
                options[field] = value
                if field != "clarify":
                    inferred[field] = value


def validate(options):
    if any(options[k] not in ARM_EVENTS for k in options.keys() & ARMS.keys()):
        return "gripper_conditions"
    if options.get("clarify"):
        return options["clarify"]
    if options.get("not_event") and not re.fullmatch(r"f[1-6](?:[|+]f[1-6])*", options.get("event", "")):
        return "event_combination"
    if "team" in options and options["team"] == options.get("not_team"):
        return "team_outcomes"
    if options.get("subject") == "team" and (options.get("reviewer") or options.get("personal")
                                             or options.get("scope") == "reason"):
        return "scope_conditions"
    if options.get("scope") == "reason" and not options.keys() & ({"test", "event", "condition"} | ARMS.keys()):
        return "reason_test"
    if options.get("evidence") == "none" and (options.get("scope") == "cited" or options.get("channel")):
        return "scope_conditions"
    if options.keys() & ARMS.keys() and (options.get("test", "pick") != "pick"
                                         or options.keys() & {"condition", "event"}):
        return "gripper_conditions"
    for field in COUNTS & options.keys():
        if not re.fullmatch(r"[0-9]{1,6}", options[field]):
            return "personal_counts"
    for outcome in OUTCOMES:
        if int(options.get("min_" + outcome, 0)) > int(options.get("max_" + outcome, 999999)):
            return "personal_counts"
    if options.get("personal") == "one_fail" and (
            int(options.get("min_fail", 0)) > 1 or int(options.get("max_fail", 1)) < 1):
        return "personal_counts"
    return None


PROMPTS = {
    "team_outcomes": ("팀 판정을 하나 선택해 주세요.", "Choose one team decision."),
    "personal_counts": ("개인 판정과 최소·최대 인원을 확인해 주세요.", "Check the individual outcome and the headcount range."),
    "event_combination": ("함께 적용할 수 없는 관측 조건입니다. 관측 단계를 선택해 주세요.",
                          "Choose the observation to apply. These conditions cannot be combined."),
    "gripper_conditions": ("그리퍼별 조건을 확인해 주세요.", "Check the conditions for each gripper."),
    "test_conditions": ("어느 검사에서 찾을지 선택해 주세요.", "Select a test to search."),
    "scope_conditions": ("검사 기록, 개인 사유, 직접 인용 중에서 근거 범위를 선택해 주세요.",
                         "Choose test history, a selected reason or a direct citation."),
    "reason_test": ("개인 사유를 확인할 검사나 조건을 선택해 주세요.",
                    "Choose a test or condition to check against the selected reasons."),
    "numeric": ("측정값과 비교 단위를 확인해 주세요.", "Check the measurement and comparison unit."),
}


def clarification(code, inferred):
    ko, en = PROMPTS[code]
    return {"results": [], "related": [], "inferred": inferred, "applied": [], "applied_en": [],
            "clarification": ko, "clarification_en": en}
