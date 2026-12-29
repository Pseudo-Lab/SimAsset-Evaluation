"""Rank case-search candidates from a caller-supplied visible round snapshot."""

import math
import operator
import re
import unicodedata

from .case_constraints import (
    ARMS, COUNTS, NEGATED_PICK, OUTCOMES, apply_constraints, arm_constraints, arm_runs,
    clarification, opinion_constraints, validate,
)
from .case_matches import match_evidence


TESTS = {
    "settle": ("가만히 두기", "Settle"),
    "drop": ("낙하", "Drop"),
    "joint": ("관절 검사", "Joint"),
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
    "completed": ("완료된 검사", "Completed test"),
    "success_skip": ("한 그리퍼 집기 성공 · 다른 그리퍼 건너뜀", "One gripper succeeded and the other was skipped"),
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
    "video": ("외형 또는 충돌 형상 영상", "Visual or collision video"),
    "timeseries": ("시계열", "Time series"),
    "image": ("정지 이미지", "Still image"),
    "any": ("인용 파일 있음", "Has cited file"),
    "timed": ("인용 시각 있음", "Has timestamp"),
    "none": ("인용 없음", "No citations"),
    "history": ("검사 기록 있음", "Test history"),
    "reason": ("개인 사유로 선택", "Selected individual reason"),
    "cited": ("직접 인용", "Direct citation"),
    "team": ("팀", "Team"),
    "personal": ("개인", "Individual"),
}
FIELDS = {
    "test": ("검사", "Test"),
    "condition": ("조건", "Condition"),
    "event": ("관측", "Observation"),
    "team": ("팀 판정", "Team decision"),
    "personal": ("개인 판정", "Individual decision"),
    "scope": ("근거 범위", "Evidence scope"),
    "subject": ("인용 주체", "Citation author"),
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
OP_ALIAS = {"이상": ">=", "이하": "<=", "이내": "<=", "미만": "<", "초과": ">", "넘은": ">", "넘는": ">", "넘었": ">"}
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
    ("peak20", r"(?:최대|순간).{0,10}(?:침투|관통|침하)|파고들|peak\s*pen(?:etration)?"),
    ("turn90", r"축\s*이탈|axis\s*deviation"),
    ("topple", r"(?:낙하|drop).{0,20}(?:전도|넘어짐|toppl)"),
    ("f1", r"(?:접근|approach).{0,18}(?:실패|밀리|fail)"),
    ("f2", r"(?:패드|pad).{0,12}(?:관통|튕김|penetrat|rebound)"),
    ("f3", r"(?:두\s*(?:패드|쪽)|양쪽|both\s*(?:pads|fingers)).{0,25}(?:닿지|접촉\s*실패|miss|fail to touch)"),
    ("f4", r"(?:들기|들다가|들면서|들어\s*올리(?:기|다가|는\s*중)|lift(?:ing)?)[^,;]{0,18}?(?:실패|미끄러|떨어|fail|slip)|(?:손|그리퍼).{0,18}올라가.{0,18}따라오지|못\s*들어\s*올|들어\s*올리지\s*못|들지\s*못|could(?:n.t| not)\s*lift"),
    ("f5", r"(?:운반|이송|옮기(?:다가|면서|는\s*(?:중|도중))|transport|carry(?:ing)?)[^,;]{0,25}?(?:실패|미끄러|놓침|돌았|떨어|fail|turn|slip)|(?:failed|dropped)\s+(?:while|during)\s+carry(?:ing)?"),
    ("f6", r"(?:내려놓|놓기|release).{0,20}(?:넘어|전도|미정지|실패|fail|toppl)"),
    ("success", r"(?:잡기|집기|파지)(?:\s*검사)?\s*(?:(?:에)?\s*성공|(?:는|가)?\s*(?:됐|되었))|검사상\s*성공|(?:pick|grasp)(?:\s+test)?\s*success|(?:succeeded|successful)\s+(?:at\s+)?(?:the\s+)?(?:pick|grasp)"),
    ("pick_fail", r"(?:집기|파지|pick|grasp)(?:\s*(?:검사|test))?\s*(?:는|가|에|에서)?\s*(?:실패|fail)"),
    ("skip", r"건너(?:뛰|뛴|뜀)|스킵|\bskip(?:ped)?\b"),
    ("completed", r"(?:파지|집기|낙하|회전|pick|drop|spin)(?:\s*(?:검사|test))?\s*(?:를|가|는)?\s*(?:완료|completed)|완료(?:된|한)\s*(?:파지|집기|낙하|회전)|\bcompleted\s+(?:pick|drop|spin)"),
)
EVENT_CUES = {
    "contact_jitter": r"접촉\s*떨림|가만히|미세\s*(?:움직|떨)|jitter",
    "probe_split": r"홈\s*(?:검사|에)|볼록\s*(?:분해|체)|구멍|공\s*넣기|probe|convex hull",
    "probe_fail": r"홈\s*(?:검사|에)|공\s*넣기|probe",
}
TEAM_ROLE = r"팀(?:에서|의|이|은|도)?|\bteam\b"
PERSONAL_ROLE = r"개인(?:\s*(?:판정|의견))?|평가자|\bindividuals?\b|\breviewers?\b"
OUTCOME = r"미확정|미정|불통과|불합격|합격|탈락|통과|보류|\b(?:pending|inconclusive|fail(?:ed)?|pass(?:ed)?|reject(?:ed)?|accept(?:ed)?)\b"
TEAM_PENDING = re.compile(
    r"(?:팀(?:의)?\s*)?(?:판정|결론|결정)[^,;.!?]{0,12}?(?:안\s*(?:난|나|했|내)|나지\s*않|내지\s*못|못\s*(?:낸|내|했)|미정|아직\s*없|이\s*없)"
    r"|(?:not\s+yet\s+decided|(?:has|did)\s+not\s+decide(?:d)?|(?:hasn.t|didn.t)\s+decide(?:d)?|"
    r"no\s+(?:final\s+)?(?:decision|verdict)|(?:decision|verdict)\s+(?:still\s+)?(?:undecided|unresolved))"
)
REVIEWER_NUMBERS = {
    "영": 0, "제로": 0, "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7,
    "여덟": 8, "아홉": 9, "열": 10, "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
REVIEWER_COUNT = re.compile(
    rf"(?<![가-힣a-z0-9])(?:(?P<before>최소|최대|at least|at most|more than|fewer than|exactly)\s+)?"
    rf"(?P<count>\d{{1,6}}|{'|'.join(REVIEWER_NUMBERS)})\s*(?:명|사람|\b(?:reviewers?|people|person)\b)"
    rf"(?:\s*(?P<after>이상|이하|이내|초과|미만|만))?"
)
SKIP_NOT_RUN = re.compile(r"(?:검사|집기|파지)(?:를|는|가|도)?\s*(?:안\s*(?:한|했|함|해)|하지\s*않|미실시)|\b(?:not\s+run|did\s+not\s+run|unrun)\b")
OTHER_GRIPPER = re.compile(r"나머지|다른\s*(?:한\s*)?(?:쪽|그리퍼|집게)|반대쪽|\b(?:the\s+other|second)\b")
GRIPPER = r"그리퍼|집게|grippers?"
ALTERNATIVE = re.compile(r"또는|혹은|거나|아니면|중\s*(?:하나|하나라도)|\bor\b|[/|]")
JOINT = re.compile(r"및|그리고|동시에|모두|와|과|\band\b|\+")
CITATION_CUE = re.compile(r"근거\s*(?:(?:외형|충돌\s*형상)\s*)?(?:영상|파일|자료|장면|로|를)|(?:직접\s*)?인용|증거\s*(?:영상|파일)|\b(?:cit(?:e|ed|ation)|evidence)\b")
HISTORY_CUE = re.compile(r"검사\s*(?:이력|기록)|실행\s*(?:이력|기록)|\b(?:test|run)\s+history\b")
REASON_CUE = re.compile(r"사유(?:로|에|는|가|를)?|이유(?:로|에|는|가|를)?|때문|\breason\b")
EVENT_ABSENT = re.compile(
    r"^\s*(?:이|가|은|는|도|을|를)?\s*(?:(?:모두|전부|둘\s*다)\s*)?"
    r"(?:(?:(?:단\s*)?(?:한|1|0)\s*번(?:도)?|전혀)\s*"
    r"(?:(?:발생|관측|기록)(?:하지\s*않|\s*없)|안\s*(?:나|나타)|없)|"
    r"(?:어느\s*쪽에서도|어디에도)\s*(?:없|발생하지\s*않)|"
    r"(?:발생|관측|기록)되지\s*않|발생하지\s*않|(?:발생한|나온)\s*적(?:이)?\s*없|없|"
    r"\b(?:never|absent|did\s+not\s+(?:occur|happen)|was\s+not\s+(?:observed|recorded))\b)"
)
CLARIFY_FIELDS = {
    "team_outcomes": {"team"},
    "personal_counts": {"personal", "min_fail", "max_fail"},
    "event_combination": {"event"},
    "gripper_conditions": {"condition", "event"},
    "test_conditions": {"test"},
    "scope_conditions": {"scope"},
}
TEST_PATTERNS = {
    "joint": r"관절\s*(?:검사|영상|파일|기록|이력|실행)|\bjoint\s+(?:test|clip|video|run)\b",
    "settle": r"(?:가만히 두기|정지|접촉 떨림|침하)\s*검사|\bsettle test\b",
    "drop": r"(?:낙하|떨어뜨리기)\s*(?:검사|영상|파일|기록|이력|실행|완료|기본|30\s*(?:°|도))|기울인\s*낙하|\bdrop\s+(?:test|clip|video|run)\b",
    "incline": r"(?:경사|빗면)\s*검사|\bincline test\b",
    "probe": r"(?:홈|프로브)\s*(?:검사|파일|영상|기록|이력)|\bprobe\s+(?:test|clip|video|file)\b",
    "spin": r"(?:회전|스핀)\s*검사|\bspin test\b",
    "pick": r"(?:파지|집어\s*옮기기|집기)\s*(?:검사|영상|파일|기록|이력|실행|완료)|\b(?:pick|grasp)\s+(?:test|clip|video|run)\b",
}
CONDITION_PATTERNS = {
    "tilt30": r"(?:30\s*(?:°|도)(?:로)?\s*(?:기울|낙하)|낙하\s*30\s*(?:°|도)|\btilt[\s_-]*30\b)",
    "yaw90": r"\byaw90\b|요\s*90\s*(?:°|도)",
    "base": r"기본\s*(?:조건|낙하)|낙하\s*기본|\bbase\s+(?:condition|drop)\b",
    "single_hull": r"단일\s*볼록체|\bsingle hull\b",
    "decomposed": r"분해형|\bdecomposed hull\b",
}
OUTCOME_ALIAS = {
    "미확정": "pending", "미정": "pending", "불통과": "fail", "탈락": "fail", "통과": "pass", "보류": "inconclusive",
    "불합격": "fail", "합격": "pass",
    "failed": "fail", "passed": "pass", "rejected": "fail", "reject": "fail", "accepted": "pass", "accept": "pass",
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
    pattern = rf"([<>]=?|=|over |under |at least |at most )?\s*({NUMBER})\s*({UNIT})\s*(?:를|을)?\s*({'|'.join(OP_ALIAS)})?"
    for match in re.finditer(pattern, query):
        before, value, source_unit, after = match.groups()
        number = _convert(value, source_unit, unit)
        if number is not None:
            before = {"over ": ">", "under ": "<", "at least ": ">=", "at most ": "<="}.get(before, before)
            return number, OP_ALIAS.get(after, before or "=")
    return None


def _run_event(run, event, op, threshold):
    if event == "skip":
        return run.get("status") == "skipped"
    if run.get("status") != "completed":
        return False
    if event == "completed":
        return True
    test = run["test_type"]
    if run.get("extra_kind") == "parts" and test in ("spin", "incline"):
        return False  # Body-only spin and root-based ramp metrics have no whole-asset event rule.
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
    if kind == "trajectory" and (filename.startswith("timeseries") or
                                 (filename == "soft_steps.csv" and artifact.get("channel") == "soft")):
        return "timeseries"
    if kind == "screenshot":
        return "image"
    return None


def _matching_point(point, artifact, options):
    channel = _channel(artifact)
    if options.get("channel") == "video":
        if channel not in {"visual", "collision"}:
            return False
    elif options.get("channel") and channel != options["channel"]:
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


def _negated(text, match):
    return bool(
        NEGATION_BEFORE.search(text[max(0, match.start() - 15):match.start()])
        or NEGATION_AFTER.match(text[match.end():])
    )


def _infer_team(query, inferred):
    outcomes = set()
    for part in re.split(rf"(?={TEAM_ROLE}|{PERSONAL_ROLE})|[,;.!?]", query):
        role = re.match(TEAM_ROLE, part)
        if not role:
            continue
        clause = part[role.end():]
        if TEAM_PENDING.search(clause):
            outcomes.add(("team", "pending"))
            continue
        match = re.search(OUTCOME, clause)
        if not match:
            continue
        raw = match.group()
        key = "not_team" if _negated(clause, match) else "team"
        outcomes.add((key, OUTCOME_ALIAS.get(raw, raw)))
        tail = clause[match.end():]
        second = re.match(rf"\s*(?:이|가|이거나|이면서)?\s*(?:또는|혹은|거나|나|와|과|및|and\b|or\b|/)\s*({OUTCOME})", tail)
        if second:
            raw = second.group(1)
            outcomes.add(("team", OUTCOME_ALIAS.get(raw, raw)))
    if len(outcomes) > 1:
        inferred["clarify"] = "team_outcomes"
    elif outcomes:
        key, outcome = outcomes.pop()
        inferred[key] = outcome


def _infer_personal(query, inferred):
    # Read counts and opinions outside team clauses, so a team rejection
    # cannot supply a missing outcome for an individual count.
    clauses = [
        part for part in re.split(rf"(?={TEAM_ROLE}|{PERSONAL_ROLE})|[,;.!?]", query)
        if not re.match(TEAM_ROLE, part)
    ]
    personal = " ".join(clauses)
    matches = list(REVIEWER_COUNT.finditer(personal))
    raw = re.search(rf"{OUTCOME}|반대|\b(?:dissent(?:ed)?|disagreed)\b", personal)
    actor = re.search(PERSONAL_ROLE, personal)
    if not raw or not (actor or matches):
        return
    if _negated(personal, raw):
        inferred["clarify"] = "personal_counts"
        return
    outcome = OUTCOME_ALIAS.get(raw.group(), raw.group())
    if outcome in {"반대", "dissent", "dissented", "disagreed"}:
        outcome = "fail"
    if not matches:
        inferred["personal"] = outcome
        return
    if outcome != "fail" or ALTERNATIVE.search(personal[matches[0].end():matches[-1].start()]):
        inferred["clarify"] = "personal_counts"
        return
    minimums, maximums = [], []
    for match in matches:
        count = match["count"]
        count = int(count) if count.isdigit() else REVIEWER_NUMBERS[count]
        bound = match["after"] or match["before"]
        if bound in {"이상", "최소", "at least", "초과", "more than"}:
            minimums.append(count + (bound in {"초과", "more than"}))
        elif bound in {"이하", "이내", "최대", "at most", "미만", "fewer than"}:
            maximums.append(count - (bound in {"미만", "fewer than"}))
        else:
            minimums.append(count)
            maximums.append(count)
    minimum, maximum = max(minimums, default=0), min(maximums, default=None)
    if maximum is not None and minimum > maximum:
        inferred["clarify"] = "personal_counts"
    elif minimum == maximum == 1:
        inferred["personal"] = "one_fail"
    else:
        if minimum > 0:
            inferred["personal"] = "fail"
        if minimums:
            inferred["min_fail"] = str(minimum)
        if maximum is not None:
            inferred["max_fail"] = str(maximum)


def _infer_stages(query, inferred):
    codes = [(match.group(), match) for match in FAILURE_CODE.finditer(query)]
    stages = codes or [
        (event, match) for event, pattern in EVENT_PATTERNS if FAILURE_CODE.fullmatch(event)
        for match in re.finditer(pattern, query)
    ]
    stages.sort(key=lambda item: item[1].start())
    if not stages:
        return False
    positive = [(event, match) for event, match in stages
                if not (_negated(query, match) or EVENT_ABSENT.match(query[match.end():]))]
    if len(stages) > 1 and len(positive) == len(stages) - 1 and EVENT_ABSENT.match(query[stages[-1][1].end():]):
        # The shared predicate in "F4와 F5가 없었다" applies to the
        # preceding stage names as well.
        if all(re.fullmatch(r"\s*(?:와|과|와의|및|/|또는|나|\band\b|\bor\b)\s*",
                            query[left.end():right.start()])
               for (_, left), (_, right) in zip(stages, stages[1:])):
            positive = []
    if re.search(r"\bneither\s+gripper|어느\s*(?:그리퍼|집게|쪽)도", query):
        positive = []
    if not positive:
        inferred["not_event"] = "true"
    # "RG6에서 F3가 아닌 F4" corrects a single code for the same arm.
    correction = (len(stages) == 2 and positive == stages[1:]
                  and stages[0][0] != stages[1][0] and inferred.get("condition") in GRIPPERS
                  and re.fullmatch(r"\s*(?:이|가)?\s*아닌\s*", query[stages[0][1].end():stages[1][1].start()]))
    if positive and len(positive) != len(stages) and not correction:
        inferred["clarify"] = "event_combination"
    for (_, left), (_, right) in zip(stages, stages[1:]):
        connector = query[left.end():right.start()]
        if not positive and ALTERNATIVE.search(connector) and EVENT_ABSENT.match(query[left.end():]):
            inferred["clarify"] = "event_combination"
    selected = positive or stages
    connectors = [
        query[left.end():right.start()] for (_, left), (_, right) in zip(selected, selected[1:])
    ]
    all_stages = any(JOINT.search(connector) and not ALTERNATIVE.search(connector) for connector in connectors)
    any_stage = any(ALTERNATIVE.search(connector) for connector in connectors)
    if re.match(r"\s*(?:둘\s*)?중\s*(?:하나|한\s*개)", query[selected[-1][1].end():]):
        all_stages = False
    if positive and all_stages and any_stage:
        inferred["clarify"] = "event_combination"
    keys = dict.fromkeys(event for event, _ in selected)
    inferred["event"] = ("+" if all_stages and positive else "|").join(keys)
    return True


def _infer_runs(query, inferred):
    rg6 = re.search(r"(?<![a-z0-9])rg6(?:_160)?(?![a-z0-9])", query)
    rhp12 = re.search(r"(?<![a-z0-9])rhp12(?:_106)?(?![a-z0-9])", query)
    both = re.search(rf"(?:두|양쪽)\s*(?:{GRIPPER})|(?:{GRIPPER})\s*(?:둘\s*다|모두)|(?:both|neither)\s*grippers?|양쪽\s*(?:다|에서)|둘\s*다", query)
    either = re.search(rf"\beither\b|(?:rg6(?:_160)?|rhp12(?:_106)?)\s*(?:또는|나|혹은|or|/)|둘\s*중\s*하나|두\s*(?:{GRIPPER})\s*중\s*하나", query)
    if both or (rg6 and rhp12) or re.search(r"\beither gripper|둘\s*중\s*하나", query):
        inferred["condition"] = "either" if either else "both"
    elif rg6 or rhp12:
        inferred["condition"] = "rg6_160" if rg6 else "rhp12_106"
    grip_condition = inferred.get("condition") in GRIPPERS | {"both", "either"}
    tests = [test for test, pattern in TEST_PATTERNS.items() if re.search(pattern, query)]
    if not tests and inferred.get("scope") in {"cited", "reason"}:
        tests = [
            test for test, pattern in {
                "pick": r"파지|집기|집어\s*옮기기|\b(?:pick|grasp)\b",
                "drop": r"낙하|떨어뜨리기|\bdrop\b",
                "spin": r"회전|스핀|\bspin\b",
                "settle": r"가만히\s*두기|침하|\bsettle\b",
                "incline": r"빗면|경사|\bincline\b",
                "probe": r"홈\s*검사|프로브|\bprobe\b",
            }.items() if re.search(pattern, query)
        ]
    if len(tests) > 1:
        inferred["clarify"] = "test_conditions"
    plain_event = next((
        event for event, pattern in EVENT_PATTERNS
        if not FAILURE_CODE.fullmatch(event)
        and (match := re.search(pattern, query)) and not _negated(query, match)
    ), None)
    explicit_skip = next(pattern for event, pattern in EVENT_PATTERNS if event == "skip")
    skip = bool(re.search(explicit_skip, query) and plain_event != "completed"
                or SKIP_NOT_RUN.search(query))
    pair_success = plain_event == "success" or re.search(
        r"성공|들었|들어\s*올렸|집었|succeeded|successful|\blifted\b|\bpicked\s+up\b", query
    )
    paired = pair_success and skip and OTHER_GRIPPER.search(query) and (
        grip_condition or re.search(GRIPPER, query)
    )
    stages = _infer_stages(query, inferred)
    if paired and stages:
        inferred["clarify"] = "event_combination"
    if not stages and paired:
        inferred["condition"] = "both"
        inferred["event"] = "success_skip"
    elif not stages and skip and (grip_condition or tests or plain_event == "skip"):
        inferred["event"] = "skip"
        if plain_event in {"success", "completed"}:
            inferred["clarify"] = "event_combination"
    elif not stages and plain_event:
        inferred["event"] = plain_event
    elif not stages and grip_condition:
        failure = re.search(rf"(?:{GRIPPER}|rg6|rhp12).{{0,22}}?(?:실패|\bfail(?:ed|ure)?\b)", query)
        if failure:
            inferred["event"] = "success" if _negated(query, failure) else "pick_fail"
    # Without an explicit completed outcome, "not successful" can include
    # a skipped run. Never silently apply the opposite positive condition.
    if NEGATED_PICK.search(query) and (grip_condition or "pick" in tests or re.search(r"집기|파지|그리퍼", query)):
        if not (inferred.get("event") == "success" and re.search(r"실패하지\s*않", query)
                and not (rg6 and rhp12)):
            inferred.pop("event", None)
            inferred["clarify"] = "gripper_conditions"
    if inferred.get("event") in {None, "skip", "completed"} and len(tests) == 1:
        inferred["test"] = tests[0]
    if inferred.get("test") == "drop" and _numeric_query(query, "mm"):
        inferred["event"] = "peak20"
    if "condition" not in inferred and inferred.get("event") != "probe_split":
        for condition, pattern in CONDITION_PATTERNS.items():
            if re.search(pattern, query):
                inferred["condition"] = condition
                break


def _query_filters(query, options, suppressed):
    inferred = {}
    _infer_team(query, inferred)
    _infer_personal(query, inferred)
    cited = CITATION_CUE.search(query)
    history = HISTORY_CUE.search(query)
    reason = REASON_CUE.search(query)
    if cited:
        inferred["scope"] = "cited"
        if re.search(r"영상|장면|\b(?:video|clip)\b", query):
            inferred["channel"] = "video"
        team_actor = bool(re.search(TEAM_ROLE, query))
        personal_actor = bool(re.search(PERSONAL_ROLE, query))
        if team_actor and personal_actor and not re.search(r"구분\s*없이|상관없이|\beither\b", query):
            cue = r"\s*(?:판정\s*|의견\s*|결론\s*)?(?:근거|인용|evidence|citation)"
            team_actor = bool(re.search(rf"(?:{TEAM_ROLE}){cue}", query))
            personal_actor = bool(re.search(rf"(?:{PERSONAL_ROLE}){cue}", query))
        if team_actor != personal_actor:
            subject = "team" if team_actor else "personal"
            if subject not in inferred:
                inferred["subject"] = subject
    elif history:
        inferred["scope"] = "history"
    elif reason and (inferred.get("personal") or not re.search(TEAM_ROLE, query)):
        inferred["scope"] = "reason"
    if cited and history or reason and history:
        inferred["clarify"] = "scope_conditions"
    # By itself, a stated test and a personal outcome implies a selected
    # reason. Explicit history or citation wording takes precedence.
    _infer_runs(query, inferred)
    if ("scope" not in inferred and inferred.get("personal") in {"fail", "one_fail"}
            and "test" in inferred and not inferred.get("event")):
        inferred["scope"] = "reason"
    if inferred.get("scope") == "reason" and "personal" not in inferred and re.search(r"불통과|탈락", query):
        inferred["personal"] = "fail"
    if re.search(r"충돌\s*형상|collision\s*(?:view|video|shape)", query):
        inferred["channel"] = "collision"
    elif re.search(r"외형\s*영상|visual\s*(?:view|video)", query):
        inferred["channel"] = "visual"
    if re.search(r"(?:^|\W)isaac(?:\s+sim)?\b", query):
        inferred["simulator"] = "isaac"
    if (cited and options.get("scope") not in {None, "cited"}) or "scope" in suppressed and cited:
        inferred.pop("channel", None)
        inferred.pop("subject", None)
    reserved = options.keys() | set(suppressed)
    active = {key: value for key, value in inferred.items() if key not in reserved}
    if "event" not in active:
        active.pop("not_event", None)
    if "team" in reserved:
        active.pop("not_team", None)
    if "personal" in reserved:
        active.pop("min_fail", None)
        active.pop("max_fail", None)
        if inferred.get("scope") == "reason" and not reason:
            active.pop("scope", None)
    if CLARIFY_FIELDS.get(active.get("clarify"), set()) & reserved:
        active.pop("clarify", None)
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
        if key == "event" and ("+" in value or "|" in value):
            parts = [EVENTS.get(event, (event, event)) for event in re.split(r"[+|]", value)]
            joiners = (" 및 ", " and ") if "+" in value else (" 또는 ", " or ")
            desc = tuple(joiners[i].join(pair[i] for pair in parts) for i in range(2))
        if key == "event" and value in NUMERIC:
            suffix = f" {options['op']} {options['threshold']:g} {NUMERIC[value][2]}"
            desc = tuple(label + suffix for label in desc)
        if key == "event" and options.get("not_event"):
            desc = (f"{desc[0]} 제외", f"Exclude {desc[1]}")
        for idx, label in enumerate(desc):
            labels[idx].append(f"{pair[idx]} · {label}")
    low, high = options.get("min_fail"), options.get("max_fail")
    if low is not None and low == high:
        labels[0].append(f"개인 불통과 · {low}명")
        labels[1].append(f"Individual failures · Exactly {low}")
    else:
        if low is not None:
            labels[0].append(f"개인 불통과 · {low}명 이상")
            labels[1].append(f"Individual failures · At least {low}")
        if high is not None:
            labels[0].append(f"개인 불통과 · {high}명 이하")
            labels[1].append(f"Individual failures · At most {high}")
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


def _group_runs(runs):
    groups = {}
    for run in runs:
        # Each caller supplies one round and asset variant. Keep metadata
        # boundaries explicit where they are also present on individual runs.
        key = tuple(run.get(field) for field in (
            "test_type", "round_id", "variant_id", "asset_sha256", "asset_version",
            "seed", "common_hash", "simulator_version",
        ))
        groups.setdefault(key, []).append(run)
    return groups.values()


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
    stages = re.split(r"[+|]", event) if event else []
    op, threshold = options.get("op"), options.get("threshold")
    if event == "success_skip":
        paired = []
        for group in _group_runs(run for run in candidates if run["test_type"] == "pick"):
            successes = [run for run in group if _run_event(run, "success", op, threshold)]
            skips = [run for run in group if _run_event(run, "skip", op, threshold)]
            for run in successes + skips:
                others = skips if run in successes else successes
                if run["condition"] in GRIPPERS and any(
                    other["condition"] in GRIPPERS - {run["condition"]} for other in others
                ):
                    paired.append(run)
        return paired or None
    if options.get("not_event"):
        # An observed counterexample anywhere in the selected scope refutes
        # the absence condition, even when another seed would match alone.
        if any(_run_event(run, stage, op, threshold) for run in candidates for stage in stages):
            return None
        candidates = [
            run for run in candidates
            if run["test_type"] == "pick" and run.get("status") == "completed"
            and (run.get("metrics") or {}).get("success") in (0, 1)
            and (run.get("metrics") or {}).get("fail_code") != "F0"
        ]
    elif event:
        candidates = [
            run for run in candidates
            if any(_run_event(run, stage, op, threshold) for stage in stages)
        ]
    pair = GRIPPERS if condition == "both" else {"single_hull", "decomposed"} if event == "probe_split" else None
    require_all = event and "+" in event
    if pair or require_all:
        candidates = [
            run for group in _group_runs(candidates)
            if (not pair or {run["condition"] for run in group} == pair)
            and (not require_all or all(
                any(_run_event(run, stage, op, threshold) for run in group) for stage in stages
            ))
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
    matched_runs = _matching_runs(summary.get("runs") or [], options)
    if matched_runs is None:
        return None
    if options.keys() & ARMS.keys():
        matched_runs = arm_runs(_group_runs(matched_runs or summary["runs"]), options, _run_event)
        if matched_runs is None:
            return None
    context = match_evidence(row, matched_runs, options, _matching_point)
    if context is None:
        return None
    sources = [_source(row_id, key, text, cited, terms, signals, semantic)
               for key, text, cited in context.sources]
    scope = options.get("scope", "history")
    needs_citations = scope == "cited" or "channel" in options or "evidence" in options
    personal = options.get("personal")
    run_ids = {run["run_id"] for run in matched_runs}
    asset_score, _ = _keyword_score(f"{summary['asset']} {display_name}", terms, signals)
    lex = max((source["lex"] for source in sources), default=0)
    sem = max((source["sem"] for source in sources), default=0)
    has_match = direct or not query or structured_query or asset_score > 0 or lex > 0
    if not (has_match or sem):
        return None
    sources.sort(key=lambda source: (-source["lex"], -source["sem"], source["key"]))
    strong = [
        source for source in sources
        if needs_citations or scope == "reason"
        or personal or options.get("reviewer") or any(
            options.get("min_" + vote) and source["key"] in voters for vote, voters in context.voters.items()
        )
        or source["lex"] > 0
        or (source["sem"] == sem > 0 and not lex)
        or (source["key"] == "@team" and options.get("team"))
        or (direct and not terms)
    ]
    reviewers = [source["key"] for source in strong if source["key"] != "@team"]
    points = [(source["key"], point) for source in strong for point, _ in source["cited"]]
    if scope == "reason":
        run_ids = {rid for key in reviewers for rid in context.reason_runs[key]}
    if needs_citations and options.get("evidence") != "none":
        run_ids = {point["run_id"] for _, point in points}
    else:
        run_ids.update(point["run_id"] for _, point in points)
    cue = EVENT_CUES.get(options.get("event"))
    excerpt_sources = sorted(
        strong, key=lambda source: not (cue and re.search(cue, source["text"], re.IGNORECASE)),
    )
    excerpt_source = next((source for source in excerpt_sources if source["text"]), None)
    snippet = _excerpt(excerpt_source["text"], terms, signals, cue) if excerpt_source else ""
    return {
        "id": row_id, "reviewers": reviewers, **context.describe(reviewers, points),
        "citation_only": bool(needs_citations or scope == "reason"),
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
    prose = "" if exact_name else query
    explicit = options
    options, inferred, structured_query = _query_filters(prose, explicit, suppressed)
    apply_constraints(prose, explicit, suppressed, options, inferred)
    inferred.pop("clarify", None)
    if issue := validate(options):
        return clarification(issue, inferred)
    structured_query = bool(named or inferred or structured_query)
    if not structured_query and (explicit or suppressed):
        # An explicit correction replaces the original predicate. Do not
        # search for the now-removed condition as literal free text.
        structured_query = bool(_query_filters(prose, {}, set())[1] or arm_constraints(prose)
                                or opinion_constraints(prose))
    if options.get("event") in NUMERIC:
        default = NUMERIC[options["event"]][3]
        options["op"] = options.get("op", ">")
        options["threshold"] = _number(options.get("threshold", default))
        if options["threshold"] is None or options["op"] not in COMPARE:
            return clarification("numeric", inferred)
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
    for key in sorted(options.keys() & (COUNTS - {"min_fail", "max_fail"})):
        side, vote = key.split("_")
        result["applied"].append(f"{OUTCOMES[vote]} · {options[key]}명 " + ("이상" if side == "min" else "이하"))
        result["applied_en"].append(f"{vote.title()} · {side} {options[key]}")
    for key in sorted(ARMS.keys() & options.keys()):
        label = key.split("_")[0].upper()
        for index, field in enumerate(("applied", "applied_en")):
            event = options[key]
            wording = EVENTS[event.removeprefix("not_")][index]
            if event.startswith("not_"):
                wording = f"{wording} 제외" if not index else f"Exclude {wording}"
            result[field].append(f"{label} · {wording}")
    if identifiers:
        rows = [r for r in rows if identifiers.intersection(
            ASSET_ID.findall(_normal(r["s"]["asset"])) + [_normal(r["id"])])]
    if named and len(rows) == 1:
        summary = rows[0]["s"]
        result["applied"].append("에셋 · " + (summary.get("display_name_ko") or summary["asset"]))
        result["applied_en"].append("Asset · " + summary["asset"])
    if (identifiers or named) and len(rows) == 1 and ("team" in options or "not_team" in options):
        actual = (rows[0].get("team") or {}).get("outcome", "pending")
        if options.get("team", actual) != actual or options.get("not_team") == actual:
            result["named_team_outcome"] = actual
    if not options and re.fullmatch(r"(?:실패|fail(?:ure|ed)?)[.!?]?", query):
        return {
            "results": [],
            "inferred": {},
            "applied": ["검사 실패 또는 팀 불통과를 선택하세요."],
            "applied_en": ["Choose a test failure or a team fail decision."],
        }
    # Defer the provider call until after condition and asset resolution.
    # A hard condition must not cost an embedding request or expand the set.
    if callable(semantic):
        semantic = semantic(rows, query) if rows and not (structured_query or identifiers) else None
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
