"""Rank case-search candidates from a caller-supplied visible round snapshot."""

import math
import operator
import re
import unicodedata


TESTS = {
    "settle": ("가만히 두기", "Settle"),
    "drop": ("낙하", "Drop"),
    "incline": ("빗면", "Incline"),
    "probe": ("홈 검사", "Probe"),
    "spin": ("회전", "Spin"),
    "pick": ("집어 옮기기", "Pick and carry"),
}
EVENTS = {
    "success": ("집기 성공", "Pick success"),
    "pick_fail": ("집기 실패", "Pick failure"),
    "contact_jitter": ("접촉 떨림", "Contact jitter"),
    "topple": ("낙하 전도", "Toppled on drop"),
    "peak20": ("낙하 시 최대 침투", "Peak penetration on drop"),
    "mismatch": ("빗면 예측 불일치", "Incline mode mismatch"),
    "mu_missing": ("빗면 마찰계수 값 없음", "Incline friction value missing"),
    "probe_fail": ("홈 검사 실패", "Probe failure"),
    "probe_split": ("단일 볼록체 실패 및 분해형 통과", "Single hull failed and decomposed hull passed"),
    "turn90": ("안정 예상 회전의 최대 축 이탈", "Peak axis deviation on an expected-stable spin"),
    "skip": ("건너뛴 검사", "Skipped test"),
    "f1": ("접근 실패 F1", "Approach failure F1"),
    "f2": ("닫기 단계 관통·튕김 F2", "Close penetration or rebound F2"),
    "f3": ("닫기 단계 접촉 실패 F3", "Close contact failure F3"),
    "f4": ("들기 실패 F4", "Lift failure F4"),
    "f5": ("운반 실패 F5", "Transport failure F5"),
    "f6": ("놓기 실패 F6", "Release failure F6"),
}
VALUES = {
    "pass": ("통과", "Pass"),
    "fail": ("불통과", "Fail"),
    "pending": ("미확정", "Pending"),
    "inconclusive": ("보류", "Inconclusive"),
    "one_fail": ("불통과 한 명", "Exactly one fail"),
    "both": ("RG6 및 RHP12", "RG6 and RHP12"),
    "rg6_160": ("RG6", "RG6"),
    "rhp12_106": ("RHP12", "RHP12"),
    "either": ("RG6 또는 RHP12", "RG6 or RHP12"),
    "visual": ("외형 영상", "Visual video"),
    "collision": ("충돌 형상 영상", "Collision video"),
    "timeseries": ("시계열", "Time series"),
    "image": ("정지 이미지", "Still image"),
    "any": ("인용 파일 있음", "Has cited file"),
    "timed": ("인용 시각 있음", "Has timestamp"),
    "none": ("인용 없음", "No citations"),
}
FIELDS = {
    "test": ("검사", "Test"),
    "condition": ("조건", "Condition"),
    "event": ("관측", "Observation"),
    "team": ("팀 판정", "Team decision"),
    "personal": ("개인 판정", "Individual decision"),
    "channel": ("채널", "Channel"),
    "reviewer": ("평가자", "Reviewer"),
    "evidence": ("근거", "Evidence"),
}
GRIPPERS = {"rg6_160", "rhp12_106"}
# Settings for cosine scores from multilingual text embeddings. When a query has
# a strong match, weaker semantic-only candidates must also stay near that match.
MIN_SIMILARITY = 0.30
SIMILARITY_WINDOW = 0.15
KEYWORD_WEIGHT = 0.001
COMPARE = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "=": operator.eq}
NUMERIC = {
    "peak20": ("drop", "peak_pen", "mm", 20.0),
    "turn90": ("spin", "axis_dev_max_deg", "°", 90.0),
}
UNIT_SCALE = {("m", "mm"): 1_000, ("cm", "mm"): 10, ("rad", "°"): 180 / math.pi}
UNIT_ALIAS = {"deg": "°", "degree": "°", "degrees": "°", "도": "°", "밀리미터": "mm", "센티미터": "cm"}
NUMBER = r"[-+]?(?:\d+(?:\.\d+)?|\.\d+)"
UNIT = r"mm|cm|m\b|°|degrees?\b|deg\b|도|rad\b|밀리미터|센티미터"
OP_ALIAS = {"이상": ">=", "이하": "<=", "이내": "<=", "미만": "<", "초과": ">"}
FAILURE_CODE = re.compile(r"(?<![a-z0-9])f[1-6](?![a-z0-9])")
ASSET_ID = re.compile(r"(?<![a-z0-9])(?:[dn]\d{5}|\d{6}|[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(?![a-z0-9])")
NEGATION_AFTER = re.compile(
    r"^\s*(?:이|가|은|는|도|을|를)?\s*"
    r"(?:(?:하|나|나오|나타나|발생하)?지\s*(?:않|못)|제외|없|아니|아닌|안\s*보|거의\s*(?:없|안|보이지\s*않)|보이지\s*않)"
)
NEGATION_BEFORE = re.compile(r"(?:\bno\b|\bnot\b|\bwithout\b|(?:^|\s)안)\s*$")
STOP = re.compile(
    r"^(?:the|and|but|was|were|with|where|when|for|a|an|in|of|it|case|cases|shows?|about|test|thing"
    r"|경우|사례|현상|물건|어떤|있는|있었|있었나요|합니다|되나요|돼요|있어요|찾아줘|장면|의견|지적한|문제였던|검사상|근데)$"
)

# Concepts connect the vocabulary of asset names, reviewer notes and questions.
# Each member is a contextual alternative, before any token-level matching.
CONCEPTS = tuple(re.compile(pattern) for pattern in (
    r"그리퍼|그립퍼|집게|손안|손 안|gripper",
    r"그릇|보울|\bbowl\b",
    r"\b병\w*|보틀|\bbottle\b",
    r"선반|\brack\b|\bshelf\b",
    r"빵|\bbread\b",
    r"바구니|\bbasket\b",
    r"뚜껑|마개|\blid\b",
    r"본체|밑받침|받침|몸체|\bbody\b",
    r"따로\s*(?:움직이지|분리되지)|붙어|고정된|한\s*(?:몸체|덩어리)|하나(?:로|의 덩어리)|결합|단일\s*메시|fused|attached|connected",
    r"표면\s*(?:그림|무늬)|텍스[처쳐]|색상|\b색\b|texture|color",
    r"사용 가능|물리\s*영향\s*없|물리\s*상호작용.{0,12}문제가?\s*없|통과로\s*(?:구분|판정|평가)|usable|acceptable",
    r"빠졌|빠지긴|누락|없어진|missing",
    r"바닥(?:면)?|지면|floor|ground",
    r"미끄러(?:지)?|밀리|밀린|slid(?:e|ing)?|slip",
    r"미세(?:하게)?|잔떨림|subtle",
    r"흔들|떨림|떠는|진동|jitter|wobbl|vibrat|shak",
    r"가만히|정지\s*(?:후|상태)|정치|standstill|stationary",
    r"그리퍼\s*(?:안|사이)|손\s*안|in (?:the )?(?:hand|gripper)",
    r"빙\s*돌|회전|돌아|기울|rotat|turn",
    r"옮기|운반|이송|transport|carry",
    r"공이|공을|구슬|물체가\s*들어|\bball\b",
    r"홈\s*(?:검사|에)|오목부|\bprobe\b|recess|cavity",
    r"나누|분해|decompos|\bsplit\b",
    r"칼끝|칼이|칼날|칼\b|knife",
    r"끝으로|칼끝|날 끝|자루 끝|on (?:its|the) tip",
    r"서\s*(?:있|있는)|선\s*채|세워진|stood|standing",
    r"양쪽|두\s*(?:패드|쪽)|both\s*pads?",
    r"손가락|패드|fingers?|pads?",
    r"따라오지|들리지|들지\s*못|들기|lift",
    r"접촉|닿|contact|touch",
    r"충돌\s*(?:형상|메[시쉬]|체)|collision\s*(?:shape|mesh|geometry)",
))

EVENT_PATTERNS = (
    ("probe_split", r"(?:홈|공|probe|ball|single hull).{0,40}(?:나누|분해|decompos|split)"),
    ("probe_fail", r"(?:홈|공|probe|ball).{0,25}(?:실패|안\s*들어|들어가지\s*않|fail|doesn.t fit)"),
    ("contact_jitter", r"(?:가만히|정지\s*후|at rest).{0,30}(?:흔들|떨림|jitter)|접촉\s*떨림|contact jitter"),
    ("mismatch", r"(?:빗면|경사|incline|ramp).{0,25}(?:불일치|예측과 다|mismatch)"),
    ("mu_missing", r"(?:마찰계수|mu_k_eff|friction).{0,16}(?:미산출|누락|값\s*없|missing)"),
    ("peak20", r"(?:최대|순간).{0,10}(?:침투|관통)|파고들|peak\s*pen(?:etration)?"),
    ("turn90", r"축\s*이탈|axis\s*deviation"),
    ("topple", r"(?:낙하|drop).{0,20}(?:전도|넘어짐|toppl)"),
    ("f1", r"(?:접근|approach).{0,18}(?:실패|밀리|fail)"),
    ("f2", r"(?:패드|pad).{0,12}(?:관통|튕김|penetrat|rebound)"),
    ("f3", r"(?:두\s*(?:패드|쪽)|양쪽|both\s*(?:pads|fingers)).{0,25}(?:닿지|접촉\s*실패|miss|fail to touch)"),
    ("f4", r"(?:들기|들다가|들면서|lift).{0,18}(?:실패|미끄러|떨어|fail|slip)|(?:손|그리퍼).{0,18}올라가.{0,18}따라오지|못\s*들어\s*올|들어\s*올리지\s*못|들지\s*못|could(?:n.t| not)\s*lift"),
    ("f5", r"(?:운반|이송|옮기는\s*(?:중|도중)|transport|carry).{0,25}(?:실패|미끄러|놓침|돌았|떨어|fail|turn|slip)"),
    ("f6", r"(?:내려놓|놓기|release).{0,20}(?:넘어|전도|미정지|실패|fail|toppl)"),
    ("success", r"(?:잡기|집기|파지)(?:\s*검사)?(?:에)?\s*성공|검사상\s*성공|(?:pick|grasp)(?:\s+test)?\s*success"),
    ("pick_fail", r"(?:집기|파지|pick|grasp).{0,12}(?:실패|fail)"),
    ("skip", r"건너[뛴뜀]|\bskipped\b"),
)
EVENT_CUES = {
    "contact_jitter": r"접촉\s*떨림|가만히|미세\s*(?:움직|떨)|jitter",
    "probe_split": r"홈\s*(?:검사|에)|볼록\s*(?:분해|체)|구멍|공\s*넣기|probe|convex hull",
    "probe_fail": r"홈\s*(?:검사|에)|공\s*넣기|probe",
}
TEAM_PATTERN = re.compile(
    r"(?:팀(?:에서|의)?|\bteam\b).{0,12}?(미확정|불통과|통과|보류|pending|inconclusive|fail(?:ed)?|pass(?:ed)?|reject(?:ed)?)"
)
PERSONAL_PATTERN = re.compile(
    r"(?:개인(?:\s*판정)?|평가자|individual(?:\s*decision)?|reviewer).{0,10}?"
    r"(?:(한\s*명|1\s*명|one)\s*(?:만)?\s*)?"
    r"(불통과|통과|보류|fail(?:ed)?|pass(?:ed)?|inconclusive|reject(?:ed)?)"
    r"(?:\s*(한\s*명|1\s*명|once))?"
)
TEST_PATTERNS = {
    "settle": r"(?:가만히 두기|정지|접촉 떨림)\s*검사|\bsettle test\b",
    "drop": r"(?:낙하|떨어뜨리기)\s*검사|\bdrop test\b",
    "incline": r"(?:경사|빗면)\s*검사|\bincline test\b",
    "probe": r"홈\s*검사|\bprobe test\b",
    "spin": r"(?:회전|스핀)\s*검사|\bspin test\b",
    "pick": r"(?:파지|집어 옮기기|집기)\s*검사|\bpick test\b",
}
CONDITION_PATTERNS = {
    "tilt30": r"(?:30\s*(?:°|도)\s*(?:기울|낙하)|\btilt30\b)",
    "yaw90": r"\byaw90\b|요\s*90\s*(?:°|도)",
    "base": r"기본\s*조건|\bbase condition\b",
    "single_hull": r"단일\s*볼록체|\bsingle hull\b",
    "decomposed": r"분해형|\bdecomposed hull\b",
}
OUTCOME_ALIAS = {
    "미확정": "pending", "불통과": "fail", "통과": "pass", "보류": "inconclusive",
    "failed": "fail", "passed": "pass", "rejected": "fail", "reject": "fail",
}


def _normal(text):
    return unicodedata.normalize("NFC", str(text or "")).casefold()


def _prose(text):
    return re.sub(r"[_-]+", " ", _normal(text))


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _convert(value, source, target):
    number = _number(value)
    source = UNIT_ALIAS.get(_normal(source), _normal(source))
    if source == target:
        return number
    scale = UNIT_SCALE.get((source, target))
    return number * scale if scale is not None and number is not None else None


def _numeric_query(query, unit):
    match = re.search(rf"([<>]=?|=|over |under |at least |at most )?\s*({NUMBER})\s*({UNIT})\s*(이상|이하|이내|미만|초과)?", query)
    if not match:
        return None
    before, value, source_unit, after = match.groups()
    number = _convert(value, source_unit, unit)
    if number is None:
        return None
    before = {"over ": ">", "under ": "<", "at least ": ">=", "at most ": "<="}.get(before, before)
    return number, OP_ALIAS.get(after, before or "=")


def _run_event(run, event, op, threshold):
    if event == "skip":
        return run.get("status") == "skipped"
    if run.get("status") != "completed":
        return False
    test = run["test_type"]
    metrics = run.get("metrics") or {}
    if event in NUMERIC:
        required_test, metric, unit, _ = NUMERIC[event]
        if test != required_test or (event == "turn90" and metrics.get("expected_stable") != 1):
            return False
        measured = _convert(metrics.get(metric), (run.get("units") or {}).get(metric), unit)
        return measured is not None and COMPARE[op](measured, threshold)
    if test == "pick":
        if event == "success":
            return metrics.get("success") == 1
        if event == "pick_fail":
            return metrics.get("success") == 0 and metrics.get("fail_code") != "F0"
        return event in {"f1", "f2", "f3", "f4", "f5", "f6"} and metrics.get("success") == 0 and _normal(metrics.get("fail_code")) == event
    if test == "probe":
        return (
            event == "probe_fail" and metrics.get("probe_pass") == 0
            or event == "probe_split" and (
                run["condition"] == "single_hull" and metrics.get("probe_pass") == 0
                or run["condition"] == "decomposed" and metrics.get("probe_pass") == 1
            )
        )
    if test == "settle":
        return event == "contact_jitter" and metrics.get("settle_class") == "contact_jitter"
    if test == "drop":
        return event == "topple" and metrics.get("toppled") == 1
    if test == "incline":
        return (
            event == "mismatch" and metrics.get("mode_match") == 0
            or event == "mu_missing" and ("mu_k_eff" not in metrics or metrics["mu_k_eff"] is None)
        )
    return False


def _channel(artifact):
    filename = _normal(artifact.get("filename"))
    kind = artifact.get("artifact_type")
    if kind == "video":
        if filename == "clip_collision.mp4":
            return "collision"
        if filename == "clip_visual.mp4":
            return "visual"
    if kind == "trajectory" and filename.startswith("timeseries"):
        return "timeseries"
    if kind == "screenshot":
        return "image"
    return None


def _citations(points, artifacts, run_ids):
    return [
        (point, artifacts[key]) for point in points
        if (key := (point.get("run_id"), point.get("artifact_id"))) in artifacts
        and (run_ids is None or key[0] in run_ids)
    ]


def _matching_point(point, artifact, options):
    channel = _channel(artifact)
    if options.get("channel") and channel != options["channel"]:
        return False
    if options.get("evidence") != "timed":
        return True
    seconds = _number(point.get("seconds"))
    if seconds is None or seconds < 0:
        return False
    if channel == "timeseries":
        return True
    if channel in {"visual", "collision"}:
        duration = _number(artifact.get("duration"))
        return duration is None or seconds < duration
    return False


def _evidence_matches(citations, options):
    if options.get("evidence") == "none":
        return not citations and not options.get("channel")
    return any(_matching_point(point, artifact, options) for point, artifact in citations)


def _negated(text, match):
    return bool(
        NEGATION_BEFORE.search(text[max(0, match.start() - 15):match.start()])
        or NEGATION_AFTER.match(text[match.end():])
    )


def _query_filters(query, options, suppressed):
    inferred = {}
    team = TEAM_PATTERN.search(query)
    if team:
        outcome = team.group(1)
        if _negated(query, team) or NEGATION_BEFORE.search(query[team.start():team.start(1)]):
            inferred["not_team"] = OUTCOME_ALIAS.get(outcome, outcome)
        else:
            inferred["team"] = OUTCOME_ALIAS.get(outcome, outcome)
    elif re.search(r"팀(?:의)?\s*(?:판정|결론|결정).{0,8}(?:안\s*난|안\s*나|나지\s*않|미정|아직\s*없)", query):
        inferred["team"] = "pending"
    personal = PERSONAL_PATTERN.search(query)
    if personal and not _negated(query, personal):
        before, raw_outcome, after = personal.groups()
        outcome = OUTCOME_ALIAS.get(raw_outcome, raw_outcome)
        inferred["personal"] = "one_fail" if outcome == "fail" and (before or after) else outcome
    codes = list(FAILURE_CODE.finditer(query))
    if codes:
        positive = [m.group() for m in codes if not _negated(query, m)]
        if not positive:
            inferred["not_event"] = "true"
        stages = list(dict.fromkeys(positive or [m.group() for m in codes]))
        connector = query[codes[0].end():codes[-1].start()]
        require_all = re.search(r"및|그리고|동시에|모두|와|과|\band\b", connector)
        inferred["event"] = ("+" if require_all and positive else "|").join(stages)
    else:
        for event, pattern in EVENT_PATTERNS:
            match = re.search(pattern, query)
            if match and not _negated(query, match):
                inferred["event"] = event
                break
    rg6 = re.search(r"(?<![a-z0-9])rg6(?:_160)?(?![a-z0-9])", query)
    rhp12 = re.search(r"(?<![a-z0-9])rhp12(?:_106)?(?![a-z0-9])", query)
    both = re.search(r"(?:두|양쪽)\s*(?:그리퍼|집게)|(?:그리퍼|집게)\s*(?:둘\s*다|모두)|both\s*grippers", query)
    either = re.search(r"either|(?:rg6|rhp12)\s*(?:또는|나|혹은|or)|둘\s*중\s*하나|두\s*(?:그리퍼|집게)\s*중\s*하나", query)
    if both or (rg6 and rhp12) or re.search(r"either gripper", query):
        inferred["condition"] = "either" if either else "both"
    elif rg6 or rhp12:
        inferred["condition"] = "rg6_160" if rg6 else "rhp12_106"
    if "event" not in inferred and inferred.get("condition") in GRIPPERS | {"both", "either"}:
        failure = re.search(r"(?:그리퍼|집게|grippers?|rg6|rhp12).{0,22}?(?:실패|\bfail(?:ed|ure)?\b)", query)
        if failure:
            inferred["event"] = "success" if _negated(query, failure) else "pick_fail"
    if "event" not in inferred:
        for test, pattern in TEST_PATTERNS.items():
            if re.search(pattern, query):
                inferred["test"] = test
                break
    if inferred.get("test") == "drop" and _numeric_query(query, "mm"):
        inferred["event"] = "peak20"
    if "condition" not in inferred and inferred.get("event") != "probe_split":
        for condition, pattern in CONDITION_PATTERNS.items():
            if re.search(pattern, query):
                inferred["condition"] = condition
                break
    if re.search(r"충돌\s*형상|collision\s*(?:view|video|shape)", query):
        inferred["channel"] = "collision"
    if re.search(r"(?:^|\W)isaac(?:\s+sim)?\b", query):
        inferred["simulator"] = "isaac"
    active = {key: value for key, value in inferred.items() if key not in options and key not in suppressed}
    if "event" not in active:
        active.pop("not_event", None)
    if "team" in options or "team" in suppressed:
        active.pop("not_team", None)
    options = options | active
    if options.get("event") in NUMERIC:
        override = _numeric_query(query, NUMERIC[options["event"]][2])
        if override:
            number, op = override
            for key, value in (("threshold", str(number)), ("op", op)):
                if key not in options and key not in suppressed:
                    active[key] = value
                    options[key] = value
    return options, active, bool(inferred.keys() & options.keys())


def _labels(options, identifiers):
    labels = [[], []]
    for key, pair in FIELDS.items():
        if key not in options:
            continue
        value = options[key]
        desc = (TESTS if key == "test" else EVENTS if key == "event" else VALUES).get(value, (value, value))
        if key == "event" and value in NUMERIC:
            suffix = f" {options['op']} {options['threshold']:g} {NUMERIC[value][2]}"
            desc = tuple(label + suffix for label in desc)
        if key == "event" and options.get("not_event"):
            desc = (f"{desc[0]} 제외", f"Exclude {desc[1]}")
        for idx, label in enumerate(desc):
            labels[idx].append(f"{pair[idx]} · {label}")
    for identifier in sorted(identifiers):
        for idx, prefix in enumerate(("ID", "ID")):
            labels[idx].append(f"{prefix} · {identifier.upper()}")
    if options.get("not_team"):
        ko, en = VALUES[options["not_team"]]
        labels[0].append(f"팀 판정 · {ko} 제외")
        labels[1].append(f"Team decision · Exclude {en}")
    if options.get("simulator"):
        labels[0].append("시뮬레이터 · Isaac Sim")
        labels[1].append("Simulator · Isaac Sim")
    return {"applied": labels[0], "applied_en": labels[1]}


def _matching_runs(runs, options):
    """Return matching runs, or None when a required run or pair is missing."""
    test, condition, event = (options.get(key) for key in ("test", "condition", "event"))
    if not (test or condition or event or options.get("simulator")):
        return []
    if condition in {"both", "either"}:
        conditions = GRIPPERS
    elif condition:
        conditions = {condition}
    else:
        conditions = None
    candidates = [
        run for run in runs
        if (not test or run["test_type"] == test)
        and (conditions is None or run["condition"] in conditions)
        and (not options.get("simulator") or options["simulator"] in _normal(run.get("simulator_version")))
    ]
    # A single run has only one failure code. An AND across stages needs
    # separate runs from the same seed and protocol of this asset.
    stages = re.split(r"[+|]", event) if event else []
    if options.get("not_event"):
        candidates = [
            run for run in candidates
            if run["test_type"] == "pick" and run.get("status") == "completed"
            and (run.get("metrics") or {}).get("success") in (0, 1)
            and (run.get("metrics") or {}).get("fail_code") != "F0"
            and not any(_run_event(run, stage, ">", 0) for stage in stages)
        ]
    elif event:
        candidates = [
            run for run in candidates
            if any(_run_event(run, stage, options.get("op"), options.get("threshold")) for stage in stages)
        ]
    pair = GRIPPERS if condition == "both" else {"single_hull", "decomposed"} if event == "probe_split" else None
    require_all = event and "+" in event
    if pair or require_all:
        groups = {}
        for run in candidates:
            key = run["test_type"], run.get("seed"), run.get("common_hash")
            groups.setdefault(key, []).append(run)
        candidates = [
            run for group in groups.values()
            if (not pair or {run["condition"] for run in group} == pair)
            and (not require_all or set(stages) <= {
                _normal(run["metrics"].get("fail_code")) for run in group
            })
            for run in group
        ]
    return candidates or None


def _terms(text):
    words = set()
    for token in re.findall(r"[가-힣a-z]+\d*", _prose(text)):
        if len(token) < 2 or STOP.fullmatch(token):
            continue
        if re.fullmatch(r"[가-힣]+", token):
            token = re.sub(r"(?:입니다|에서는|에서|으로|에는|이랑|랑|하고|도중에|에는|처럼|에게|을|를|의|은|는|이|가|에|과|와)$", "", token)
        if len(token) >= 2:
            words.add(token)
    return words


def _signals(text):
    return {
        index: {not _negated(text, match) for match in pattern.finditer(text)}
        for index, pattern in enumerate(CONCEPTS) if pattern.search(text)
    }


def _keyword_score(text, terms, signals):
    prose = _prose(text)
    match_signals = _signals(prose)
    shared = {
        index for index, polarity in signals.items() if polarity & match_signals.get(index, set())
    }
    denied = (signals.keys() & match_signals.keys()) - shared
    term_hits = sum(
        token in prose and not all(
            _negated(prose, match) for match in re.finditer(re.escape(token), prose)
        )
        for token in terms
    )
    # For longer queries with no recognized concept, a lone overlapping word
    # such as a material name is too weak to surface a case.
    if not signals and len(terms) >= 3 and 2 * term_hits < len(terms):
        return 0, False
    # A term that appears only in the opposite polarity cannot add keyword value.
    score = 3 * len(shared) + term_hits - 3 * len(denied)
    return max(score, 0), bool(denied and not shared)


def _excerpt(text, terms, signals, cue):
    clauses = re.split(r"(?<=[.!?。])\s+|\n+", text)
    return max(
        clauses,
        key=lambda clause: (bool(cue and re.search(cue, clause, re.IGNORECASE)),
                            _keyword_score(clause, terms, signals)[0]),
        default="",
    )


def _source(row_id, key, text, cited, terms, signals, semantic):
    score, contradicted = _keyword_score(text, terms, signals)
    similarity = _number(semantic.get((row_id, key))) if text and not contradicted else None
    return {
        "key": key, "text": text, "cited": cited, "lex": score,
        "sem": similarity if similarity is not None and similarity >= MIN_SIMILARITY else 0,
    }


def _candidate(row, query, options, structured_query, identifiers, terms, signals, semantic):
    row_id = row["id"]
    summary = row["s"]
    asset = _normal(summary["asset"])
    if identifiers and not identifiers & set(ASSET_ID.findall(asset) + [_normal(row_id)]):
        return None
    name = asset.removesuffix("_sim")
    unqualified = re.sub(r"^(?:libero|palatial)_", "", name)
    aliases = {_prose(value) for value in (asset, name, unqualified)}
    display_name = _normal(summary.get("display_name_ko")).strip()
    direct = bool(identifiers or (query and query == display_name)
                  or (len(query) >= 3 and _prose(query) in aliases))
    team = row.get("team")
    outcome = (team or {}).get("outcome") or "pending"
    if options.get("team", outcome) != outcome or options.get("not_team") == outcome:
        return None
    opinions = summary.get("opinions") or []
    personal = options.get("personal")
    if personal == "one_fail":
        if sum(opinion.get("outcome") == "fail" for opinion in opinions) != 1:
            return None
        personal = "fail"
    selected = [
        opinion for opinion in opinions
        if opinion.get("outcome") == (personal or opinion.get("outcome"))
        and opinion["reviewer_id"] == options.get("reviewer", opinion["reviewer_id"])
    ]
    if (personal or options.get("reviewer")) and not selected:
        return None
    runs = summary.get("runs") or []
    matched_runs = _matching_runs(runs, options)
    if matched_runs is None:
        return None
    run_ids = {run["run_id"] for run in matched_runs}
    artifacts = {
        (run["run_id"], artifact["artifact_id"]): artifact
        for run in runs for artifact in run.get("artifacts", [])
    }
    sources = []
    needs_citations = "channel" in options or "evidence" in options
    evidence_scope = run_ids or None
    for opinion in selected:
        cited = _citations(opinion.get("evidence_points") or [], artifacts, evidence_scope)
        if not needs_citations or _evidence_matches(cited, options):
            sources.append(_source(
                row_id, opinion["reviewer_id"], opinion.get("memo") or "",
                cited, terms, signals, semantic,
            ))
    details = (team or {}).get("details") or {}
    team_citations = _citations(details.get("evidence") or [], artifacts, evidence_scope)
    team_allowed = not (personal or options.get("reviewer"))
    if team and team_allowed and (not needs_citations or _evidence_matches(team_citations, options)):
        sources.append(_source(row_id, "@team", details.get("memo") or "", team_citations, terms, signals, semantic))
    if options.get("evidence") == "none" and team_allowed:
        all_citations = team_citations + [
            item for opinion in opinions
            for item in _citations(opinion.get("evidence_points") or [], artifacts, evidence_scope)
        ]
        if all_citations:
            return None
    elif needs_citations and not sources:
        return None
    if not sources and (personal or options.get("reviewer")):
        return None

    asset_score, _ = _keyword_score(f"{summary['asset']} {display_name}", terms, signals)
    lex = max((source["lex"] for source in sources), default=0)
    sem = max((source["sem"] for source in sources), default=0)
    has_match = direct or not query or structured_query or asset_score > 0 or lex > 0
    if not (has_match or sem):
        return None
    sources.sort(key=lambda source: (-source["lex"], -source["sem"], source["key"]))
    strong = [
        source for source in sources
        if needs_citations
        or personal or options.get("reviewer")
        or source["lex"] > 0
        or (source["sem"] == sem > 0 and not lex)
        or (source["key"] == "@team" and options.get("team"))
        or (direct and not terms)
    ]
    cited_run_ids = {
        point["run_id"] for source in strong for point, artifact in source["cited"]
        if _matching_point(point, artifact, options)
    }
    if needs_citations and options.get("evidence") != "none":
        run_ids = cited_run_ids
    else:
        run_ids.update(cited_run_ids)
    cue = EVENT_CUES.get(options.get("event"))
    excerpt_sources = sorted(
        strong, key=lambda source: not (cue and re.search(cue, source["text"], re.IGNORECASE)),
    )
    excerpt_source = next((source for source in excerpt_sources if source["text"]), None)
    snippet = _excerpt(excerpt_source["text"], terms, signals, cue) if excerpt_source else ""
    return {
        "id": row_id, "reviewers": [source["key"] for source in strong if source["key"] != "@team"],
        "team_match": bool(team and options.get("team")) or any(source["key"] == "@team" for source in strong),
        "run_ids": sorted(run_ids),
        "snippet": snippet,
        "snippet_source": excerpt_source["key"] if excerpt_source else None,
        "_direct": direct, "_keep": has_match, "_lex": 2 * asset_score + lex, "_sem": sem,
    }


def _named_rows(rows, query):
    """Limit results for asset identifiers and explicit labels, not generic prose."""
    if not query:
        return rows, False, False
    matches = []
    stage = FAILURE_CODE.search(query)
    for row in rows:
        asset = _normal(row["s"]["asset"])
        variants = {asset, asset.removeprefix("libero_").removesuffix("_sim"),
                    _normal(row["s"].get("display_name_ko")).strip()}
        for name in variants:
            if not name or name not in query:
                continue
            # A category such as "그릇" by itself can also be one object's label.
            explicit = " " in name or "_" in name or stage
            if query == name or (explicit and re.search(
                rf"(?<!\w){re.escape(name)}(?=\s|$|[,.?!]|(?:에서|의|는|은|를|을|이|가)(?:\s|$))", query
            )):
                matches.append((len(name), row))
    if not matches:
        return rows, False, False
    longest = max(size for size, _ in matches)
    selected = {row["id"]: row for size, row in matches if size == longest}
    return list(selected.values()), True, longest == len(query)


def search(rows, query, filters, semantic=None):
    """Apply exact filters, then combine keyword and semantic ranks within those candidates."""
    query = _normal(query).strip()
    rows, named, exact_name = _named_rows(rows, query)
    options = {key: _normal(value).strip() for key, value in filters.items()}
    suppressed = {key for key, value in options.items() if not value}
    options = {key: value for key, value in options.items() if value}
    condition = options.get("condition")
    if condition in {"rg6", "rhp12"}:
        options["condition"] = {"rg6": "rg6_160", "rhp12": "rhp12_106"}[condition]
    options, inferred, structured_query = _query_filters("" if exact_name else query, options, suppressed)
    structured_query = bool(named) or structured_query
    if options.get("event") in NUMERIC:
        default = NUMERIC[options["event"]][3]
        options["op"] = options.get("op", ">")
        options["threshold"] = _number(options.get("threshold", default))
        if options["threshold"] is None or options["op"] not in COMPARE:
            return {
                "results": [], "applied": ["수치 조건 확인"], "applied_en": ["Check numeric filter"],
                "inferred": {},
            }
    if "reviewer" in options:
        # Reviewer IDs come from the snapshot and can contain uppercase characters.
        for row in rows:
            match = next((opinion["reviewer_id"] for opinion in row["s"].get("opinions", [])
                          if _normal(opinion["reviewer_id"]) == options["reviewer"]), None)
            if match is not None:
                options["reviewer"] = match
                break
    identifiers = set() if exact_name else set(ASSET_ID.findall(query))
    result = _labels(options, identifiers)
    result["inferred"] = inferred
    if not options and re.fullmatch(r"(?:실패|fail(?:ure|ed)?)[.!?]?", query):
        return {
            "results": [],
            "inferred": {},
            "applied": ["검사 실패 또는 팀 불통과를 선택하세요."],
            "applied_en": ["Choose a test failure or a team fail decision."],
        }
    terms = _terms(ASSET_ID.sub("", query))
    signals = _signals(_prose(query))
    candidates = [
        candidate for row in rows
        if (candidate := _candidate(row, query, options, structured_query, identifiers, terms, signals, semantic or {}))
    ]
    strongest_semantic = max((candidate["_sem"] for candidate in candidates), default=0)
    semantic_floor = max(MIN_SIMILARITY, strongest_semantic - SIMILARITY_WINDOW)
    candidates = [candidate for candidate in candidates if candidate["_keep"] or candidate["_sem"] >= semantic_floor]
    # RRF rewards matches from both lists. Preserve the difference between a
    # strong keyword match and a weak partial hit, which ranks alone discard.
    scores = {candidate["id"]: KEYWORD_WEIGHT * min(candidate["_lex"], 30) for candidate in candidates}
    for field in ("_lex", "_sem"):
        ordered = sorted(candidates, key=lambda candidate: (-candidate[field], candidate["id"]))
        previous = 0
        rank = 0
        for position, candidate in enumerate(ordered, 1):
            score = candidate[field]
            if score <= 0 or (field == "_sem" and score < semantic_floor):
                break
            if score != previous:
                rank = position
                previous = score
            scores[candidate["id"]] += 1 / (60 + rank)
    candidates.sort(key=lambda candidate: (not candidate["_direct"], -scores[candidate["id"]], candidate["id"]))
    # Similarity can reorder the lexical hits but cannot turn an absent case
    # into an observed failure. Explicitly separate optional reading suggestions.
    result["results"] = []
    result["related"] = []
    for candidate in candidates:
        if candidate["_keep"]:
            group = result["results"]
        elif len(result["related"]) < 5:
            group = result["related"]
        else:
            continue
        group.append({k: v for k, v in candidate.items() if not k.startswith("_")})
    if result["results"]:
        result["related"] = []
    return result
