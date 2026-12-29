from io import BytesIO
import json
from pathlib import Path
import re
from urllib.error import HTTPError

import pytest

from simasset_review import review_hints as hints
from simasset_review.independent_reviews import close_round, reopen_round
from simasset_review.reviewers import configure
from simasset_review.rubrics import RUBRIC_FILE
from test_independent_reviews import case, open_round, submit
from test_reviewer_session import B, ROSTER, choose, client

RUBRICS = json.loads(RUBRIC_FILE.read_text(encoding='utf-8'))['rubrics']


def run(test, condition='base', name=None, status='completed'):
    return {'run_id': name or test+condition, 'test_type': test, 'condition': condition, 'seed': 0, 'execution_status': status}


def statuses(runs, metrics, rubrics=RUBRICS):
    return {r['rubric_id']: r['status'] for r in hints.check_rubrics(rubrics, runs, metrics)}


def answer(*texts, status='completed'):
    return BytesIO(json.dumps({'status': status, 'output': [{'type': 'reasoning'}, *(
        {'content': [{'type': 'output_text', 'text': text}]} for text in texts)]}).encode())


@pytest.fixture
def ai(monkeypatch):
    hints.summarize.cache_clear()
    monkeypatch.setattr(hints, '_requests', 0)
    monkeypatch.setenv('SIMASSET_AI_HINTS', '1')
    monkeypatch.setenv('SIMASSET_HINT_API_KEY', 'mock')
    monkeypatch.delenv('SIMASSET_HINT_MODEL', raising=False)
    yield monkeypatch
    hints.summarize.cache_clear()


def test_every_rule_in_the_rubric_file_is_usable():
    tests = {'settle', 'drop', 'incline', 'spin', 'pick', 'probe'}
    for rubric in RUBRICS:
        assert rubric['test_types'] and set(rubric['test_types']) <= tests
        for rule in rubric['checks']:
            assert set(rule['tests']) <= set(rubric['test_types']) and rule['label'] and rule['metric']
            assert rule['op'] == 'missing' or (rule['op'] in hints.OPERATORS and 'value' in rule and rule['unit'])


def checked(rubric_id, runs, metrics):
    return next(r for r in hints.check_rubrics(RUBRICS, runs, metrics) if r['rubric_id'] == rubric_id)


def test_a_run_that_never_settled_matches_although_another_run_settled():
    settled, sliding = run('settle'), dict(run('incline'), source_status='unsettled')
    metrics = {settled['run_id']: {'settle_time_s': (0.076, 's'), 'jitter': (0.1, 'mm/s')}}
    assert statuses([settled], metrics)['not_settling'] == 'clear'
    result = checked('not_settling', [settled, sliding], metrics)
    assert result['status'] == 'hit' and [v['run_id'] for v in result['findings']] == [sliding['run_id']]
    assert result['coverage'] == [{'metric': 'settle_time_s', 'planned': 2, 'applicable': 2, 'valid': 2}]
    # A skipped run has no measurement, which is not the same as not settling.
    assert statuses([settled, run('incline', status='skipped')], metrics)['not_settling'] == 'clear'
    assert statuses([], {})['not_settling'] == 'not_run'
    assert statuses([settled], metrics)['odd_pose'] == 'video'


@pytest.mark.parametrize('source,measurement', [
    (None, None), ('ok', None), ('diverged', None), ('ok', (1, 'ms')), ('ok', (float('nan'), 's')),
    ('ok', (-1, 's')), ('unsettled', (0.2, 's')),
])
def test_missing_or_conflicting_settling_evidence_is_not_a_timeout(source, measurement):
    drop = dict(run('drop'), source_status=source)
    metrics = {'dropbase': {'settle_time_s': measurement}} if measurement else {}
    result = checked('not_settling', [drop], metrics)
    assert result['status'] == 'not_run' and not result['findings']
    assert result['coverage'] == [{'metric': 'settle_time_s', 'planned': 1, 'applicable': 1, 'valid': 0}]


def test_incomplete_settling_does_not_hide_jitter_or_imply_all_clear():
    runs = [run('settle'), run('drop')]
    metrics = {'settlebase': {'settle_time_s': (0, 's'), 'jitter': (5, 'mm/s')}}
    assert statuses(runs, metrics)['not_settling'] == 'not_run'
    metrics['settlebase']['jitter'] = (5.1, 'mm/s')
    result = checked('not_settling', runs, metrics)
    assert result['status'] == 'hit' and [item['metric'] for item in result['findings']] == ['jitter']


@pytest.mark.parametrize('second', [{}, {'success': (0, 'count')}, {'success': (2, 'bool')},
                                    {'success': (float('nan'), 'bool')}])
def test_incomplete_grasp_is_neither_all_failed_nor_clear(second):
    runs = [run('pick', 'a'), run('pick', 'b')]
    result = checked('grasp_failure', runs, {'picka': {'success': (0, 'bool')}, 'pickb': second})
    assert result['status'] == 'not_run' and not result['findings']
    assert result['coverage'] == [{'metric': 'success', 'planned': 2, 'applicable': 2, 'valid': 1}]


def test_only_inapplicable_grippers_are_excluded_from_all_failed():
    first = run('pick', 'a')
    skipped = dict(run('pick', 'b', status='skipped'), source_status='not_applicable')
    metrics = {'picka': {'success': (0, 'bool')}}
    result = checked('grasp_failure', [first, skipped], metrics)
    assert result['status'] == 'hit' and result['findings'][0]['label'] == '집기 실패'
    assert result['coverage'] == [{'metric': 'success', 'planned': 2, 'applicable': 1, 'valid': 1}]
    assert statuses([skipped], metrics)['grasp_failure'] == 'not_run'
    assert statuses([first, run('pick', 'b', status='error')], metrics)['grasp_failure'] == 'not_run'
    assert statuses([first, dict(run('pick', 'b'), source_status='diverged')], metrics)['grasp_failure'] == 'not_run'


@pytest.mark.parametrize('value,unit,expected', [(30, 'mm', 'clear'), (30.1, 'mm', 'hit'), (90, 'm', 'not_run')])
def test_limits_and_units(value, unit, expected):
    assert statuses([run('drop')], {'dropbase': {'settle_time_s': (0.1, 's'), 'peak_pen': (value, unit)}})['penetration'] == expected


@pytest.mark.parametrize('gap,expected', [(-8.5, 'hit'), (-5, 'clear'), (5.6, 'clear')])
def test_a_gripper_closing_inside_the_surface_is_flagged(gap, expected):
    results = hints.check_rubrics(RUBRICS, [run('pick', 'a')], {'picka': {'visual_gap_mm': (gap, 'mm')}})
    [found] = [r for r in results if r['rubric_id'] == 'penetration']
    assert found['status'] == expected and found['findings'][0]['value'] == gap


def test_conditions_and_all_runs():
    spin = lambda condition: ([run('spin', condition)], {'spin'+condition: {'axis_dev_max_deg': (170, 'deg')}})
    assert statuses(*spin('geom_axis_mid'))['axis_deviation'] == 'not_run'   # the middle axis flips on good assets
    assert statuses(*spin('geom_axis_max'))['axis_deviation'] == 'hit'
    grippers = [run('pick', 'a'), run('pick', 'b')]
    result = lambda first, second: statuses(grippers, {'picka': {'success': (first, 'bool')}, 'pickb': {'success': (second, 'bool')}})
    assert (result(0, 0)['grasp_failure'], result(0, 1)['grasp_failure']) == ('hit', 'clear')


def test_a_new_rubric_needs_no_code_change():
    added = {'rubric_id': 'bounces', 'name': '여러 번 튐', 'criterion': '예시', 'test_types': ['drop'],
             'checks': [{'label': '충돌 횟수', 'tests': ['drop'], 'metric': 'n_impacts', 'op': '>', 'value': 10, 'unit': 'count'}]}
    assert statuses([run('drop')], {'dropbase': {'n_impacts': (12, 'count')}}, [added]) == {'bounces': 'hit'}


def hit_results():
    return hints.check_rubrics(RUBRICS, [dict(run('incline', name='private-run-id'), source_status='unsettled')], {})


def test_ai_can_only_name_a_matched_rubric_and_gets_no_ids(ai):
    good = json.dumps({'main_rubric': 'not_settling', 'summary': '빗면에서 멈춘 기록이 없습니다.', 'look_for': '끝 장면을 확인하세요.'})
    bodies = []

    def reply(*texts, **kwargs):
        def send(request, timeout):
            bodies.append(json.loads(request.data))
            return answer(*texts, **kwargs)
        hints.summarize.cache_clear()
        ai.setattr(hints, 'urlopen', send)
        return hints.ai_summary(hit_results())

    assert reply(good) == {'status': 'ok', **json.loads(good)}
    assert bodies[0]['model'] == hints.DEFAULT_MODEL and bodies[0]['store'] is False
    assert bodies[0]['text']['format']['schema']['properties']['main_rubric']['enum'] == ['not_settling']
    assert 'private-run-id' not in json.dumps(bodies[0])
    assert reply('extra message', good)['status'] == 'ok'   # some models add a message
    ai.setenv('SIMASSET_HINT_MODEL', 'other-model')
    reply(good)
    assert bodies[-1]['model'] == 'other-model'
    for bad in ('text', '[]', good.replace('not_settling', 'penetration'), json.dumps({'main_rubric': 'not_settling'}),
                json.dumps({'main_rubric': 'not_settling', 'summary': ' ', 'look_for': 'x'})):
        assert reply(bad) == {'status': 'unavailable'}
    assert reply(good, status='incomplete') == {'status': 'unavailable'}
    ai.setattr(hints, '_requests', hints.MAX_REQUESTS)
    assert reply(good) == {'status': 'unavailable'}


def test_ai_gets_the_names_shown_on_screen(ai):
    script = (Path(hints.__file__).parent/'static/view-model.mjs').read_text(encoding='utf-8')
    for name, labels in (('testLabel', hints.TEST_LABELS), ('conditionLabel', hints.CONDITION_LABELS)):
        shown = re.search(name+r' = value => \(\{(.*?)\}', script, re.S)[1]
        assert dict(re.findall(r"(\w+):'([^']+)'", shown)) == labels
    sent = []

    def send(request, timeout):
        sent.append(json.loads(json.loads(request.data)['input']))
        raise OSError
    ai.setattr(hints, 'urlopen', send)
    hints.ai_summary(hit_results())
    [measurement] = sent[0][0]['measurements']
    assert (measurement['test'], measurement['condition']) == ('빗면 검사', '기본 자세')
    assert 'incline' not in json.dumps(sent[0][0]['measurements'])


@pytest.mark.parametrize('code,status', [(401, 'key_rejected'), (403, 'key_rejected'), (429, 'unavailable'), (500, 'unavailable')])
def test_an_expired_key_is_a_warning(ai, code, status):
    def send(request, timeout):
        raise HTTPError(request.full_url, code, 'refused', {}, BytesIO())
    ai.setattr(hints, 'urlopen', send)
    assert hints.ai_summary(hit_results()) == {'status': status}


def test_ai_is_not_called_without_a_key_or_a_match(ai):
    ai.setattr(hints, 'urlopen', lambda *_, **__: pytest.fail('no request expected'))
    assert hints.ai_summary([]) == {'status': 'no_match'}
    ai.setenv('SIMASSET_HINT_API_KEY', ' ')
    assert hints.ai_summary(hit_results()) == {'status': 'off'}


def test_checks_open_only_after_the_round_closes(case, database, client, ai):
    variant, path, _, manifest = case
    configure(database, ROSTER)
    open_round(database, manifest)
    me, other = choose(client), choose(client, B, browser='2'*32)
    url = variant+'/review-hint?round_id='+manifest['round_id']
    calls = []

    def fail(request, timeout):
        calls.append(request)
        raise OSError
    ai.setattr(hints, 'urlopen', fail)
    submit(client, path, me, manifest, memo='private')
    submit(client, path, other, manifest)
    assert client.post(url, headers=me).status_code == 409
    close_round(database, manifest['round_id'])
    shared = client.get(url.replace('review-hint', 'shared-review'), headers=me).json()
    assert shared['ai_enabled'] is True
    assert [r['rubric_id'] for r in shared['rubrics']] == [r['rubric_id'] for r in RUBRICS]
    before = client.get(path, headers=me).json()
    assert not calls
    result = client.post(url, headers=me)
    assert result.status_code == 200, result.text
    assert result.headers['cache-control'] == 'no-store'
    # This completed fixture has no settle_time_s and no explicit timeout.
    assert {r['rubric_id'] for r in result.json()['rubrics']} == {r['rubric_id'] for r in RUBRICS}
    settling = next(r for r in result.json()['rubrics'] if r['rubric_id'] == 'not_settling')
    assert settling['status'] == 'not_run' and not settling['findings']
    assert result.json()['ai']['status'] == 'no_match' and not calls
    assert client.get(path, headers=me).json() == before
    reopen_round(database, manifest['round_id'])
    count = len(calls)
    assert client.post(url, headers=me).status_code == 409 and len(calls) == count


def test_gripper_names_in_ai_input_keep_measured_values(ai):
    sent = []

    def send(request, timeout):
        sent.extend(json.loads(json.loads(request.data)['input']))
        raise OSError

    ai.setattr(hints, 'urlopen', send)
    runs = [run('pick', 'rg6_160'), run('pick', 'rhp12_106')]
    metrics = {item['run_id']: {'visual_gap_mm': (gap, 'mm')}
               for item, gap in zip(runs, [-5.64524, -5.69538])}
    hints.ai_summary(hints.check_rubrics(RUBRICS, runs, metrics))
    found = next(rule for rule in sent if rule['rubric_id'] == 'penetration')
    assert [(m['condition'], m['value']) for m in found['measurements']] == [
        ('RG6', -5.64524), ('RHP12', -5.69538)]
