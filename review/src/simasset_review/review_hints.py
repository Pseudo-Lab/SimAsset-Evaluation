"""Rubric checks for a closed round, with an optional AI summary. No vote or decision is recorded.

The server decides which rubrics match, using the rules stored with the rubric. The AI only words
the result and picks the main reason among the matches, so the two cannot disagree.
"""
from functools import lru_cache
import json
import logging
import math
import os
from threading import Lock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .independent_reviews import check_frozen_run_metadata

DEFAULT_MODEL = 'gpt-6-luna'
MAX_REQUESTS = 250
MAX_TEXT = 200
# The names reviewers see (view-model.mjs), so the AI sentence uses the same words.
TEST_LABELS = {'joint': '관절 검사', 'probe': '홈 검사', 'incline': '빗면 검사', 'settle': '가만히 두기', 'drop': '떨어뜨리기',
               'spin': '스핀 검사', 'pick': '집어 옮기기'}
CONDITION_LABELS = {'rg6_160': 'RG6', 'rhp12_106': 'RHP12',
                    'decomposed': '볼록 분해', 'single_hull': '단일 볼록체', 'ramp45deg': '45° 빗면',
                    'base': '기본 자세', 'yaw90': '90° 돌려 놓기', 'tilt30': '30° 기울여 놓기',
                    'geom_axis_min': '최소 관성축 회전', 'geom_axis_mid': '중간 관성축 회전', 'geom_axis_max': '최대 관성축 회전'}
OPERATORS = {'>': lambda value, limit: value > limit, '<': lambda value, limit: value < limit,
             '=': lambda value, limit: value == limit}
_lock = Lock()
_requests = 0


def enabled():
    return os.getenv('SIMASSET_AI_HINTS') == '1' and bool(os.getenv('SIMASSET_HINT_API_KEY', '').strip())


def check_rule(rule, runs, metrics):
    """Count only the runs in this round. An error cannot reduce an all-runs denominator."""
    seen, found = [], []
    planned = applicable = 0
    settling = rule['metric'] == 'settle_time_s' and rule['op'] == 'missing'
    grasp = rule['metric'] == 'success' and rule.get('all_runs')
    for run in runs:
        # The single-body rules assume full-asset motion and a different incline protocol.
        if run.get('extra_kind') == 'parts' and run['test_type'] in ('spin', 'incline'):
            continue
        if run['test_type'] not in rule['tests'] or run['condition'] not in rule.get('conditions', [run['condition']]):
            continue
        planned += 1
        source = run.get('source_status')
        if source == 'not_applicable' or run['execution_status'] == 'skipped':
            continue
        applicable += 1
        if run['execution_status'] != 'completed':
            continue
        value, unit = metrics.get(run['run_id'], {}).get(rule['metric'], (None, None))
        if settling:
            # v4 records a timeout explicitly. A missing metric alone says nothing about motion.
            if source == 'unsettled':
                if value is not None:
                    continue
            elif (source not in ('ok', None) or value is None or unit != 's'
                  or not math.isfinite(value) or value < 0):
                continue
        elif grasp:
            if (source not in ('ok', None) or value is None or not math.isfinite(value)
                    or (rule.get('unit') == 'bool' and value not in (0, 1))):
                continue
        finding = {field: run[field] for field in ('run_id', 'test_type', 'condition', 'seed')} | {
            'label': rule['label'], 'metric': rule['metric'], 'op': rule['op'], 'value': value, 'unit': unit, 'limit': rule.get('value')}
        if rule['op'] == 'missing':
            seen.append(finding)
            if value is None:
                found.append(finding)
        elif value is not None and unit == rule.get('unit', unit):
            seen.append(finding)
            # '<' looks for negative values such as a gripper closing inside the surface; the others compare size.
            if OPERATORS[rule['op']](value if rule['op'] == '<' else abs(value), rule['value']):
                found.append(finding)
    if rule.get('all_runs') and len(found) != applicable:
        found = []
    elif grasp and len(found) == 1 and rule.get('value') == 0:
        # Only name the measured failure when the other gripper was out of scope.
        found[0]['label'] = '집기 실패'
    coverage = None
    if settling or grasp:
        coverage = {'metric': rule['metric'], 'planned': planned, 'applicable': applicable, 'valid': len(seen)}
    return seen, found, coverage


def check_rubrics(rubrics, runs, metrics):
    """Status per rubric: hit (worth a look, not a failure), clear, not_run (no usable result) or video (no numeric rule)."""
    results = []
    for rubric in rubrics:
        seen, found, coverage = [], [], []
        for rule in rubric['checks']:
            rule_seen, rule_found, counts = check_rule(rule, runs, metrics)
            seen += rule_seen
            found += rule_found
            if counts:
                coverage.append(counts)
        incomplete = any(c['valid'] < c['applicable'] for c in coverage)
        if not rubric['checks']:
            status = 'video'
        else:
            status = 'hit' if found else 'clear' if seen and not incomplete else 'not_run'
        # For a clear rubric, show the values closest to a limit.
        nearest = {}
        for item in seen:
            size = {'>': lambda item: abs(item['value']), '<': lambda item: -item['value']}.get(item['op'])
            if size and (item['metric'] not in nearest or size(item) > size(nearest[item['metric']])):
                nearest[item['metric']] = item
        findings = list(nearest.values()) if status == 'clear' else found
        results.append({field: rubric[field] for field in ('rubric_id', 'name', 'criterion')} |
                       {'status': status, 'findings': findings, 'coverage': coverage})
    return results


def output_texts(data):
    for item in data['output']:
        for part in item.get('content') or []:
            if part.get('type') == 'output_text':
                yield part['text']


def request_ai(payload, model, name, fields, instructions):
    global _requests
    with _lock:
        if _requests >= MAX_REQUESTS:
            raise ValueError('request limit')
        _requests += 1
    body = {
        'model': model, 'store': False, 'max_output_tokens': 2000, 'reasoning': {'effort': 'low'},
        'instructions': instructions,
        'text': {'format': {'type': 'json_schema', 'name': name, 'strict': True,
                            'schema': {'type': 'object', 'additionalProperties': False,
                                       'properties': fields, 'required': list(fields)}}},
        'input': payload,
    }
    request = Request('https://api.openai.com/v1/responses', data=json.dumps(body).encode(),
                      headers={'Content-Type': 'application/json',
                               'Authorization': 'Bearer '+os.environ['SIMASSET_HINT_API_KEY'].strip()})
    with urlopen(request, timeout=20) as response:
        data = json.load(response)
    if data['status'] != 'completed':
        raise ValueError('incomplete response')
    # Some models add an extra message, so take the first one that fits the schema.
    for text in output_texts(data):
        try:
            answer = json.loads(text)
        except ValueError:
            continue
        if (isinstance(answer, dict) and set(answer) == set(fields)
                and all(isinstance(value, str) and value.strip() and value in fields[key].get('enum', [value])
                        for key, value in answer.items())):
            return {key: value.strip()[:MAX_TEXT] for key, value in answer.items()}
    raise ValueError('unusable response')


@lru_cache(maxsize=256)
def summarize(payload, model):
    ids = [rubric['rubric_id'] for rubric in json.loads(payload)]
    fields = {'main_rubric': {'type': 'string', 'enum': ids}, 'summary': {'type': 'string'}, 'look_for': {'type': 'string'}}
    return request_ai(payload, model, 'rubric_summary', fields,
                      'The input lists rubrics worth checking by eye for a simulation asset, with the measurements '
                      'that raised them. They are not failures. A null value means the object did not come to rest '
                      'within the time limit. Pick the rubric most worth checking first as main_rubric. Write summary as one short, '
                      'natural Korean sentence that only restates the given measurements, and look_for as one short '
                      'Korean sentence telling the reviewer which movement to watch in the video, without repeating '
                      'summary. Both end in the polite -습니다 or -세요 form. Copy the test and condition names exactly '
                      'as given, including gripper names such as RG6 and RHP12. Use no other English except units. Do not decide pass or fail, guess causes, or '
                      'mention anything that is not in the input.')


def run_hint(generate):
    if not enabled():
        return {'status': 'off'}
    try:
        return {'status': 'ok', **generate(os.getenv('SIMASSET_HINT_MODEL', '').strip() or DEFAULT_MODEL)}
    except HTTPError as error:
        if error.code in (401, 403):
            logging.getLogger('uvicorn.error').warning('OpenAI rejected SIMASSET_HINT_API_KEY (%s)', error.code)
            return {'status': 'key_rejected'}
    except (ValueError, KeyError, TypeError, OSError):
        pass
    return {'status': 'unavailable'}


def ai_summary(results):
    """The AI part of the comparison. Any failure leaves the server checks as they are."""
    if not enabled():
        return {'status': 'off'}
    hits = [rubric for rubric in results if rubric['status'] == 'hit']
    if not hits:
        return {'status': 'no_match'}
    # No asset names, IDs, paths, opinions or memos are sent.
    payload = json.dumps([{
        **{field: rubric[field] for field in ('rubric_id', 'name', 'criterion')},
        'measurements': [{'test': TEST_LABELS.get(item['test_type'], item['test_type']),
                          'condition': CONDITION_LABELS.get(item['condition'], item['condition']),
                          **{key: item[key] for key in ('label', 'value', 'unit', 'limit')}}
                         for item in rubric['findings'][:8]],
    } for rubric in hits], ensure_ascii=False)
    return run_hint(lambda model: summarize(payload, model))


def hint(settings, variant_id, assignment):
    with settings.connect() as conn:
        check_frozen_run_metadata(conn, variant_id, assignment)
        rows = conn.execute('''SELECT run_id::text,metric_name,raw_value,raw_unit
            FROM run_metrics JOIN metric_definitions USING(metric_id)
            WHERE run_id=ANY(%s::uuid[]) AND valid AND metric_value IS NOT NULL''',
            ([run['run_id'] for run in assignment['runs']],)).fetchall()
    metrics = {}
    for row in rows:
        try:
            value = float(row['raw_value'])
        except ValueError:
            continue
        if math.isfinite(value):
            metrics.setdefault(row['run_id'], {})[row['metric_name']] = value, row['raw_unit']
    results = check_rubrics(assignment['rubrics'], assignment['runs'], metrics)
    return {'rubrics': results, 'ai': ai_summary(results)}
