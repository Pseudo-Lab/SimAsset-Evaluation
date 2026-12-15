from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

from simasset_review import cli
from simasset_review.independent_reviews import shared_result
from simasset_review.round_report import build_report

EXAMPLE = Path(__file__).resolve().parents[1] / 'examples/round-report.example.json'


@pytest.fixture
def snapshot():
    return json.loads(EXAMPLE.read_text(encoding='utf-8'))


def test_example_counts_frozen_opinions_once_and_distinguishes_team_states(snapshot):
    report = build_report(snapshot)
    assert report['source']['kind'] == 'synthetic'
    assert report['summary'] == {
        'public_cases': 5, 'frozen_opinions': 14, 'outcomes': {'pass': 9, 'fail': 4, 'inconclusive': 1},
        'cases_with_fail': 3,
        'team_states': {'discussion_continues': 1, 'finalized': 1, 'unconfirmed': 2, 'unknown': 1},
        'team_outcomes': {'pass': 0, 'fail': 0, 'inconclusive': 1},
    }
    assert report['excluded'] == {'evaluating': 1, 'evidence_required': 1}
    assert [(row['round_id'], row['public_cases']) for row in report['rounds']] == [
        ('example-01', 4), ('example-02', 1)]
    for bucket, failed in [('one_fail', 1), ('two_fail', 2)]:
        [row] = report['recheck'][bucket]
        assert (row['fail'], row['frozen_opinions'], row['fail_share']) == (failed, 3, failed / 3)
    assert len({row['asset_hash'] for row in report['cases']}) == 4
    assert [row['asset'] for row in report['cases']] == ['합성 큐브'] * 5


def test_server_projection_keeps_paired_and_untimed_evidence_without_counting_it_as_votes(snapshot):
    case = snapshot['cases'][0]
    [run] = case['shared_review']['runs']
    visual, collision, series = [artifact['artifact_id'] for artifact in run['artifacts']]
    fixed = shared_result({
        'publication_held': False, 'closed_at': None, 'review_ids': ['fixed-a', 'fixed-b'],
        'runs': [run],
        'reviews': [
            {'outcome': 'fail', 'reasons': ['settle:base'], 'evidence_ids': [visual, collision, series],
             'evidence_points': [{'artifact_id': visual, 'seconds': 0}, {'artifact_id': collision, 'seconds': 0}]},
            {'outcome': 'pass', 'reasons': [], 'evidence_ids': [], 'evidence_points': []},
        ],
    }, None, include_evidence=True)
    case['shared_review'].update(fixed)
    snapshot['cases'] = [case]
    report = build_report(snapshot)
    [proof] = report['evidence']
    assert report['summary']['frozen_opinions'] == 2
    assert [(scene['artifact_ids'], scene['seconds'], scene['reviews']) for scene in proof['scenes']] == [
        ([visual, collision], 0, 1), ([series], None, 1)]
    [fixed_run] = proof['runs']
    assert fixed_run['jitter'] == {'state': 'observed', 'value': 0, 'unit': 'mm/s'}
    assert fixed_run['source_namespace'] == 'synthetic-batch-01'


def test_no_private_fields_and_no_private_case_rows(snapshot):
    case = snapshot['cases'][0]
    case['shared_review']['opinions'] = [{'reviewer_name': 'PRIVATE_NAME', 'memo': 'PRIVATE_OPINION'}]
    case['team_decision']['recorder_name'] = 'PRIVATE_RECORDER'
    snapshot['cases'][1]['team_decision']['discussions'] = [{'note': 'PRIVATE_DISCUSSION'}]
    final = snapshot['cases'][2]
    final['team_decision']['decision']['details']['memo'] = 'UNREVIEWED_TEAM_TEXT'
    hidden = snapshot['cases'][5]
    hidden['shared_review'].update({'asset': 'PRIVATE_ASSET', 'outcomes': {'pass': 99}})
    hidden['team_reason'] = 'PRIVATE_REASON'
    snapshot['cases'].append(deepcopy(hidden))
    report = build_report(snapshot)
    assert report['excluded']['evaluating'] == 1
    assert all(row['variant_id'] != hidden['variant_id'] for row in report['cases'] + report['quality'])
    output = json.dumps(report)
    assert 'PRIVATE_' not in output and 'UNREVIEWED_TEAM_TEXT' not in output
    finalized = next(row['team'] for row in report['evidence'] if row['team']['state'] == 'finalized')
    assert finalized['reason'] == final['team_reason']
    assert finalized['evidence'][0]['run_id'] == final['shared_review']['runs'][0]['run_id']


@pytest.mark.parametrize('change', ['outcomes', 'status', 'asset_hash'])
def test_duplicate_conflict_cannot_emit_an_old_public_row(snapshot, change):
    copy = deepcopy(snapshot['cases'][0])
    snapshot['cases'][-1] = copy
    values = {'outcomes': {'pass': 3, 'fail': 1, 'inconclusive': 0},
              'status': 'awaiting_more', 'asset_hash': 'a' * 64}
    copy['shared_review'][change] = values[change]
    snapshot['run_details'] = []
    with pytest.raises(ValueError, match='conflicting duplicate case'):
        build_report(snapshot)


def test_missing_team_state_is_not_guessed_and_team_decision_must_match_case(snapshot):
    case = snapshot['cases'][0]
    snapshot['cases'] = [case]
    case.pop('team_decision')
    assert build_report(snapshot)['recheck']['one_fail'] == []
    case['team_decision'] = {'available': True}
    report = build_report(snapshot)
    assert report['cases'][0]['team_state'] == 'unknown'
    assert report['recheck']['one_fail'] == []
    case['team_decision'] = {'available': True, 'decision': {'outcome': 'pass',
        'details': {'kind': 'team_decision', 'round_id': 'different', 'asset_hash': 'h', 'evidence': []}}}
    with pytest.raises(ValueError, match='team-decision round or asset version'):
        build_report(snapshot)


@pytest.mark.parametrize(('status', 'metric', 'expected'), [
    ('error', {}, 'not_run'), ('skipped', {}, 'not_run'),
    ('completed', {}, 'not_reported'),
    ('completed', {'metric_name': 'jitter', 'valid': True, 'unit': 'm/s²', 'metric_value': 0}, 'invalid_unit'),
    ('completed', {'metric_name': 'jitter', 'valid': True, 'unit': 'm/s', 'metric_value': '0'}, 'invalid'),
    ('completed', {'metric_name': 'jitter', 'valid': True, 'unit': 'm/s', 'metric_value': 1e308}, 'invalid'),
    ('completed', {'metric_name': 'jitter', 'valid': False, 'unit': 'm/s', 'metric_value': None,
                   'invalid_reason': 'source_missing_or_undefined'}, 'not_reported'),
    ('completed', {'metric_name': 'jitter', 'valid': False, 'unit': 'mm/s', 'metric_value': None}, 'invalid'),
])
def test_run_errors_and_missing_or_invalid_jitter_are_not_zero(snapshot, status, metric, expected):
    detail = snapshot['run_details'][0]
    detail.update(execution_status=status, metrics=[metric] if metric else [])
    report = build_report(snapshot)
    [run] = report['evidence'][0]['runs']
    assert run['jitter'] == {'state': expected}
    assert run['execution_status'] == status
    expected_code = f'jitter_{expected}' if status == 'completed' else f'execution_{status}'
    assert any(issue['code'] == expected_code and issue['run_id'] == run['run_id'] for issue in report['quality'])
    detail['seed'] = 42
    with pytest.raises(ValueError, match='run detail does not match'):
        build_report(snapshot)


@pytest.mark.parametrize(('unit', 'value', 'expected'), [
    ('m/s', 0.00125, 1.25), ('m/s', 0, 0),
    ('mm/s', 1.25, 1.25), ('mm/s', 0, 0),
])
def test_settle_jitter_uses_api_metric_value_and_normalizes_its_unit(snapshot, unit, value, expected):
    metric = snapshot['run_details'][0]['metrics'][0]
    metric.update(unit=unit, metric_value=value, raw_unit='mm/s', raw_value='99')
    report = build_report(snapshot)
    [run] = report['evidence'][0]['runs']
    assert run['jitter'] == {'state': 'observed', 'value': expected, 'unit': 'mm/s'}
    assert not any(item['code'].startswith('jitter_') for item in report['quality'])


@pytest.mark.parametrize('execution_status', [None, 'completed', 'error', 'skipped'])
def test_other_tests_do_not_measure_settle_jitter(snapshot, execution_status):
    for case in (snapshot['cases'][0], snapshot['cases'][-1]):
        case['shared_review']['runs'][0]['test_type'] = 'drop'
    if execution_status is None:
        snapshot['run_details'] = []
    else:
        snapshot['run_details'][0].update(test_type='drop', execution_status=execution_status, metrics=[])
    report = build_report(snapshot)
    [run] = report['evidence'][0]['runs']
    assert run['jitter'] == {'state': 'not_applicable'}
    assert not any(item['code'].startswith('jitter_') for item in report['quality'])


@pytest.mark.parametrize(('outcome', 'expected_issue'), [('fail', True), ('inconclusive', True), ('pass', False)])
@pytest.mark.parametrize('omit_evidence', [False, True])
def test_final_team_decision_checks_for_required_evidence(snapshot, outcome, expected_issue, omit_evidence):
    final_case = snapshot['cases'][2]
    decision = final_case['team_decision']['decision']
    decision['outcome'] = outcome
    snapshot['cases'] = [final_case]
    assert not any(item['code'] == 'team_evidence_missing' for item in build_report(snapshot)['quality'])

    if omit_evidence:
        decision['details'].pop('evidence')
    else:
        decision['details']['evidence'] = []
    report = build_report(snapshot)
    [case] = report['cases']
    assert (case['team_state'], case['team_outcome']) == (
        ('unknown', None) if expected_issue else ('finalized', outcome))
    assert report['summary']['team_outcomes'][outcome] == (0 if expected_issue else 1)
    assert report['recheck'] == {'one_fail': [], 'two_fail': []}
    issues = [row for row in report['quality'] if row['code'] == 'team_evidence_missing']
    assert len(issues) == int(expected_issue)
    if expected_issue:
        assert issues[0]['variant_id'] == case['variant_id']
        assert issues[0]['team_outcome'] == outcome


@pytest.mark.parametrize(('closed_fields', 'expected_state'), [
    ({'closed_at': None}, 'unknown'),
    ({}, 'finalized'),
    ({'closed_at': '2026-01-01T00:00:00Z'}, 'finalized'),
])
def test_team_finalization_distinguishes_open_round_from_omitted_close_time(snapshot, closed_fields, expected_state):
    case = snapshot['cases'][2]
    team = case['team_decision']
    team.pop('closed_at')
    team.update(closed_fields)
    snapshot['cases'] = [case]
    report = build_report(snapshot)
    [row] = report['cases']
    assert row['team_state'] == expected_state
    [proof] = report['evidence']
    assert ('closed_at' in proof['team']) == bool(closed_fields)
    assert report['summary']['team_outcomes']['inconclusive'] == int(expected_state == 'finalized')
    assert any(item['code'] == 'team_decision_before_close' for item in report['quality']) == (
        expected_state == 'unknown')


@pytest.mark.parametrize(('counts', 'status', 'valid'), [
    ((1, 1, 1), 'mixed', True), ((1, 1, 1), 'hold', False), ((1, 1, 0), 'agreement', False),
    ((0, 2, 1), 'hold', True), ((2, 0, 1), 'different_reasons', False), ((0, 0, 2), 'hold', True),
    ((2, 0, 0), 'agreement', True), ((0, 2, 0), 'different_reasons', True), ((0, 2, 0), 'mixed', False),
])
def test_status_follows_public_outcome_precedence(snapshot, counts, status, valid):
    case = snapshot['cases'][3]
    snapshot['cases'] = [case]
    case['shared_review'].update(status=status, outcomes=dict(zip(('pass', 'fail', 'inconclusive'), counts)),
                                 without_structured_reason=sum(counts))
    if valid:
        assert build_report(snapshot)['cases'][0]['status'] == status
    else:
        with pytest.raises(ValueError, match='public status does not match'):
            build_report(snapshot)


@pytest.mark.parametrize(('first_hash', 'second_hash', 'excluded'), [
    ('abc', 'ABC', False), (None, None, False), ('abc', 'def', True), (None, 'abc', True),
])
def test_protocol_hashes_are_checked_within_each_public_case(snapshot, first_hash, second_hash, excluded):
    case = snapshot['cases'][3]
    snapshot['cases'] = [case, snapshot['cases'][4]]
    [run] = case['shared_review']['runs']
    run['common_hash'] = first_hash
    case['shared_review']['runs'].append(dict(run, run_id='00000000-0000-0000-0000-000000001010',
                                             common_hash=second_hash, artifacts=[], seed=1))
    report = build_report(snapshot)
    assert report['excluded'] == ({'mixed_common_protocol': 1} if excluded else {})
    assert report['summary']['public_cases'] == (1 if excluded else 2)
    assert report['summary']['frozen_opinions'] == (2 if excluded else 4)
    assert all(not excluded or row['variant_id'] != case['variant_id']
               for rows in (report['cases'], report['evidence'], report['quality']) for row in rows)


def test_quality_distinguishes_access_file_and_integrity_checks(snapshot):
    case = snapshot['cases'][0]
    [run] = case['shared_review']['runs']
    ids = [artifact['artifact_id'] for artifact in run['artifacts']]
    case['artifact_checks'] = dict(zip(ids, [403, 404, 409]))
    snapshot['cases'] = [case]
    items = build_report(snapshot)['quality']
    assert {row['artifact_id']: row['code'] for row in items if 'artifact_id' in row} == {
        ids[0]: 'artifact_restricted', ids[1]: 'artifact_unavailable', ids[2]: 'artifact_integrity_error'}
    assert any(row['code'] == 'scene_time_unrecorded' for row in items)


def test_cli_reads_without_loading_database_settings_and_rejects_invalid_input(monkeypatch, capsys, tmp_path):
    def no_settings():
        pytest.fail('the offline command loaded database settings')

    monkeypatch.setattr(cli.Settings, 'load', no_settings)
    monkeypatch.setattr(sys, 'argv', ['simasset-review', 'round-report', str(EXAMPLE)])
    cli.main()
    assert json.loads(capsys.readouterr().out)['summary']['public_cases'] == 5
    path = tmp_path / 'invalid.json'
    path.write_text('{"secret":"PRIVATE_INVALID_VALUE"}')
    monkeypatch.setattr(sys, 'argv', ['simasset-review', 'round-report', str(path)])
    with pytest.raises(SystemExit, match='2'):
        cli.main()
    captured = capsys.readouterr()
    assert captured.out == '' and 'PRIVATE_INVALID_VALUE' not in captured.err


def test_cli_does_not_emit_a_partial_report_on_conflicting_public_status(snapshot, monkeypatch, capsys, tmp_path):
    snapshot['cases'][0]['shared_review']['status'] = 'agreement'
    path = tmp_path / 'conflict.json'
    path.write_text(json.dumps(snapshot), encoding='utf-8')
    monkeypatch.setattr(sys, 'argv', ['simasset-review', 'round-report', str(path)])
    with pytest.raises(SystemExit, match='2'):
        cli.main()
    captured = capsys.readouterr()
    assert captured.out == ''
    assert 'public status does not match the frozen outcome distribution' in captured.err
