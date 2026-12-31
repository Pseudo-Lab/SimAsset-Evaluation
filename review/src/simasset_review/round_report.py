"""Build an offline report from a single snapshot of the shared-review API."""

from collections import Counter
from math import inf
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, FiniteFloat, StrictInt, StringConstraints

from .independent_reviews import OUTCOMES, MixedCommonProtocol, check_common_protocol

PublicStatus = Literal['mixed', 'hold', 'different_reasons', 'agreement']
PrivateStatus = Literal['evaluating', 'awaiting_more', 'evidence_required']
Outcome = Literal['pass', 'fail', 'inconclusive']
Count = Annotated[StrictInt, Field(ge=0)]
Seconds = Annotated[FiniteFloat, Field(ge=0)]
Nonempty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Source(BaseModel):
    kind: Literal['synthetic', 'public_snapshot']
    label: Nonempty
    captured_at: AwareDatetime


class ComparisonHeader(BaseModel):
    round_id: Nonempty
    status: PublicStatus | PrivateStatus
    asset_hash: Nonempty


class Counts(BaseModel):
    passed: Count = Field(alias='pass', serialization_alias='pass')
    fail: Count
    inconclusive: Count


class Reason(BaseModel):
    reason: Nonempty
    count: Count


class Reference(BaseModel):
    seconds: Seconds | None
    reasons: list[Nonempty]


class Artifact(BaseModel):
    artifact_id: UUID
    filename: Nonempty
    artifact_type: Nonempty
    channel: Literal['video', 'asset', 'probe', 'pick', 'soft'] | None
    cited: Count
    references: list[Reference]


class Run(BaseModel):
    run_id: UUID
    test_type: Nonempty
    condition: str | None
    seed: StrictInt
    common_hash: str | None
    artifacts: list[Artifact]


class Scene(BaseModel):
    run_id: UUID
    seconds: Seconds | None
    reviews: Count
    artifact_ids: list[UUID]
    reasons: list[Nonempty]


class PublicComparison(ComparisonHeader):
    asset: Nonempty
    rubric_version: Nonempty
    outcomes: Counts
    reasons: list[Reason]
    without_structured_reason: Count
    runs: list[Run]
    scenes: list[Scene]


class TeamEvidence(BaseModel):
    artifact_id: UUID
    seconds: Seconds | None


class DecisionDetails(BaseModel):
    kind: Literal['team_decision']
    round_id: Nonempty
    asset_hash: Nonempty
    evidence: list[TeamEvidence] = Field(default_factory=list)


class Decision(BaseModel):
    outcome: Outcome
    details: DecisionDetails


class TeamState(BaseModel):
    available: bool
    closed_at: AwareDatetime | None = None
    decision: Decision | None = None
    discussions: list[dict] = Field(default_factory=list)


class CaseInput(BaseModel):
    variant_id: UUID
    shared_review: dict
    team_decision: dict | None = None
    team_reason: Nonempty | None = None
    artifact_checks: dict[UUID, Literal[200, 206, 403, 404, 409]] = Field(default_factory=dict)


class RunConfig(BaseModel):
    condition: str | None = None
    common_hash: str | None = None


class RunDetail(BaseModel):
    run_id: UUID
    variant_id: UUID
    asset_version: Nonempty
    source_namespace: Nonempty
    test_type: Nonempty
    config: RunConfig
    seed: StrictInt
    execution_status: Literal['completed', 'error', 'skipped']
    metrics: list[dict] = Field(default_factory=list)


class Snapshot(BaseModel):
    schema_version: Literal[1]
    source: Source
    cases: list[CaseInput]
    run_details: list[RunDetail] = Field(default_factory=list)


def team_record(case, comparison, artifacts, issue):
    if case.team_decision is None:
        return {'state': 'unknown'}
    team = TeamState.model_validate(case.team_decision)
    if not team.available or 'decision' not in team.model_fields_set:
        return {'state': 'unknown'}
    closure = {}
    if 'closed_at' in team.model_fields_set:
        closure['closed_at'] = team.closed_at.isoformat() if team.closed_at else None
    if team.decision is None:
        return {'state': 'discussion_continues' if team.discussions else 'unconfirmed'} | closure

    decision = team.decision
    details = decision.details
    if (details.round_id, details.asset_hash) != (comparison.round_id, comparison.asset_hash):
        raise ValueError('team-decision round or asset version does not match shared-review')
    if any(item.artifact_id not in artifacts for item in details.evidence):
        raise ValueError('team-decision evidence is outside the public fixed runs')
    before_close = 'closed_at' in closure and team.closed_at is None
    missing_evidence = decision.outcome != 'pass' and not details.evidence
    if before_close:
        issue('team_decision_before_close', team_outcome=decision.outcome)
    if missing_evidence:
        issue('team_evidence_missing', team_outcome=decision.outcome)
    if before_close or missing_evidence:
        return {'state': 'unknown'} | closure
    return {
        'state': 'finalized',
        'outcome': decision.outcome,
        'reason': case.team_reason,
        'evidence': [item.model_dump(mode='json') | {'run_id': str(artifacts[item.artifact_id])}
                     for item in details.evidence],
    } | closure


def settle_jitter(metrics):
    jitter = [metric for metric in metrics if metric.get('metric_name') == 'jitter']
    if not jitter:
        return {'state': 'not_reported'}
    if len(jitter) != 1:
        return {'state': 'invalid'}
    [metric] = jitter
    value = metric.get('metric_value')
    if metric.get('valid') is False and value is None and metric.get('invalid_reason') == 'source_missing_or_undefined':
        return {'state': 'not_reported'}
    if metric.get('valid') is not True or type(value) not in (float, int):
        return {'state': 'invalid'}
    unit = metric.get('unit')
    if unit not in ('m/s', 'mm/s'):
        return {'state': 'invalid_unit'}
    millimeters_per_second = value * 1000 if unit == 'm/s' else value
    if not -inf < millimeters_per_second < inf:
        return {'state': 'invalid'}
    return {'state': 'observed', 'value': millimeters_per_second, 'unit': 'mm/s'}


def run_context(run, detail, case, comparison, issue):
    jitter = {'state': 'not_applicable'} if run.test_type != 'settle' else {'state': 'unavailable'}
    run_id = str(run.run_id)
    if detail is None:
        issue('run_detail_unavailable', run_id=run_id)
        return {'source_namespace': None, 'execution_status': None, 'jitter': jitter}
    expected = (case.variant_id, comparison.asset_hash, run.test_type, run.condition,
                run.seed, (run.common_hash or '').strip().lower())
    observed = (detail.variant_id, detail.asset_version, detail.test_type, detail.config.condition,
                detail.seed, (detail.config.common_hash or '').strip().lower())
    if observed != expected:
        raise ValueError('run detail does not match the public fixed run')
    if detail.execution_status != 'completed':
        issue('execution_' + detail.execution_status, run_id=run_id)
    if run.test_type == 'settle':
        jitter = settle_jitter(detail.metrics) if detail.execution_status == 'completed' else {'state': 'not_run'}
        if jitter['state'] in ('not_reported', 'invalid', 'invalid_unit'):
            issue('jitter_' + jitter['state'], run_id=run_id)
    return {'source_namespace': detail.source_namespace, 'execution_status': detail.execution_status, 'jitter': jitter}


def public_case(case, comparison, key, details):
    outcomes = comparison.outcomes.model_dump(by_alias=True)
    total = sum(outcomes.values())
    if (total < 2 or comparison.without_structured_reason > total
            or any(not 0 < reason.count <= total for reason in comparison.reasons)):
        raise ValueError('invalid public opinion totals')
    if outcomes['pass'] and outcomes['fail']:
        allowed_statuses = ('mixed',)
    elif outcomes['inconclusive']:
        allowed_statuses = ('hold',)
    else:
        allowed_statuses = ('agreement', 'different_reasons')
    if comparison.status not in allowed_statuses:
        raise ValueError('public status does not match the frozen outcome distribution')
    quality = []

    def issue(code, **location):
        quality.append(key | {'code': code} | location)

    artifact_runs, runs = {}, []
    check_codes = {403: 'artifact_restricted', 404: 'artifact_unavailable', 409: 'artifact_integrity_error'}
    for run in comparison.runs:
        for artifact in run.artifacts:
            if artifact.artifact_id in artifact_runs or artifact.cited > total:
                raise ValueError('duplicate fixed artifact or invalid citation count')
            artifact_runs[artifact.artifact_id] = run.run_id
            code = check_codes.get(case.artifact_checks.get(artifact.artifact_id))
            if code:
                issue(code, run_id=str(run.run_id), artifact_id=str(artifact.artifact_id))
        runs.append(run.model_dump(mode='json') | run_context(run, details.get(run.run_id), case, comparison, issue))
    if len({run.run_id for run in comparison.runs}) != len(runs):
        raise ValueError('duplicate fixed run')
    for scene in comparison.scenes:
        if not scene.artifact_ids or not 0 < scene.reviews <= total or any(
            artifact_runs.get(item) != scene.run_id for item in scene.artifact_ids
        ):
            raise ValueError('invalid public scene evidence')
        if scene.seconds is None:
            issue('scene_time_unrecorded', run_id=str(scene.run_id),
                  artifact_ids=[str(item) for item in scene.artifact_ids])
    if not runs:
        issue('no_fixed_runs')
    if not any(artifact.cited for run in comparison.runs for artifact in run.artifacts):
        issue('no_cited_evidence')
    team = team_record(case, comparison, artifact_runs, issue)
    row = key | {
        'asset': comparison.asset, 'rubric_version': comparison.rubric_version,
        'status': comparison.status, 'outcomes': outcomes, 'frozen_opinions': total,
        'fail_share': outcomes['fail'] / total, 'team_state': team['state'],
        'team_outcome': team.get('outcome'), 'team_closed_at': team.get('closed_at'),
    }
    evidence = key | {
        'reasons': [reason.model_dump() for reason in comparison.reasons],
        'without_structured_reason': comparison.without_structured_reason,
        'runs': runs, 'scenes': [scene.model_dump(mode='json') for scene in comparison.scenes],
        'team': team,
    }
    return row, evidence, quality


def project_case(case, details):
    header = ComparisonHeader.model_validate(case.shared_review)
    key = {'round_id': header.round_id, 'variant_id': str(case.variant_id), 'asset_hash': header.asset_hash}
    if header.status in ('evaluating', 'awaiting_more', 'evidence_required'):
        issue = case.shared_review.get('evidence_issue')
        exclusion = 'mixed_common_protocol' if (
            header.status == 'evidence_required' and issue == 'mixed_common_protocol') else header.status
        return key, exclusion
    comparison = PublicComparison.model_validate(case.shared_review)
    try:
        # The public response exposes the hash, while the server also knows the version.
        check_common_protocol(run.model_dump(include={'common_hash'}) for run in comparison.runs)
    except MixedCommonProtocol:
        return key, 'mixed_common_protocol'
    return key, public_case(case, comparison, key, details)


def round_totals(rows):
    return {
        'public_cases': len(rows),
        'frozen_opinions': sum(row['frozen_opinions'] for row in rows),
        'outcomes': {name: sum(row['outcomes'][name] for row in rows) for name in OUTCOMES},
        'cases_with_fail': sum(row['outcomes']['fail'] > 0 for row in rows),
        'team_states': dict(sorted(Counter(row['team_state'] for row in rows).items())),
        'team_outcomes': {name: sum(row['team_outcome'] == name for row in rows) for name in OUTCOMES},
    }


def build_report(payload):
    snapshot = Snapshot.model_validate(payload)
    details = {}
    for detail in snapshot.run_details:
        if detail.run_id in details and details[detail.run_id] != detail:
            raise ValueError('conflicting duplicate run detail')
        details[detail.run_id] = detail
    cases = {}
    for case in snapshot.cases:
        key, entry = project_case(case, details)
        # A round pins one version per variant. A different hash in a duplicate is a conflict.
        identity = key['round_id'], key['variant_id']
        if identity in cases and cases[identity] != (key, entry):
            raise ValueError('conflicting duplicate case in the snapshot')
        cases[identity] = key, entry

    rows, evidence, quality, rounds = [], [], [], {}
    excluded = Counter()
    recheck = {'one_fail': [], 'two_fail': []}
    for _, (key, entry) in sorted(cases.items()):
        if isinstance(entry, str):
            excluded[entry] += 1
            continue
        row, proof, issues = entry
        rows.append(row)
        evidence.append(proof)
        quality.extend(issues)
        rounds.setdefault(row['round_id'], []).append(row)
        if row['team_state'] in ('unconfirmed', 'discussion_continues') and row['outcomes']['fail'] in (1, 2):
            bucket = 'one_fail' if row['outcomes']['fail'] == 1 else 'two_fail'
            recheck[bucket].append(key | {'fail': row['outcomes']['fail'], 'frozen_opinions': row['frozen_opinions'],
                                         'fail_share': row['fail_share']})
    for entries in recheck.values():
        entries.sort(key=lambda row: -row['fail_share'])
    return {
        'schema_version': 1, 'source': snapshot.source.model_dump(mode='json'),
        'summary': round_totals(rows),
        'rounds': [{'round_id': round_id, **round_totals(items)} for round_id, items in rounds.items()],
        'cases': rows, 'recheck': recheck, 'evidence': evidence, 'quality': quality,
        'excluded': dict(sorted(excluded.items())),
    }


def read_report_input(path: Path):
    return build_report(Snapshot.model_validate_json(path.read_bytes()))
