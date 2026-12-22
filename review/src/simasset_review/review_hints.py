"""Optional second look. The model selects a measurement, never a verdict."""
from functools import lru_cache
import json
import math
import os
from threading import Lock
from urllib.request import Request, urlopen

from fastapi import HTTPException

from .independent_reviews import check_frozen_run_metadata

# No user-supplied text, names, paths or IDs are sent to the provider.
CHECKS = {
    'drop': ('first_contact_s', 'bounce_height_mm', 'peak_pen'),
    'settle': ('settle_time_s', 'jitter', 'amplitude'),
    'incline': ('mu_k_eff', 'mode_match', 'peak_pen'),
    'spin': ('axis_dev_max_deg', 'axis_dev_final_deg'),
    'probe': ('probe_depth', 'probe_floor_gap'),
    'pick': ('lift_slip_mm', 'grip_pen_mm', 'transport_slip_mm'),
}
UNITS = {'', 'mm', 'mm/s', 's', 'deg', 'bool', 'ratio', '1'}
_lock = Lock()
_requests = 0


def enabled():
    return os.getenv('SIMASSET_AI_HINTS') == '1' and bool(os.getenv('SIMASSET_HINT_API_KEY','').strip())


@lru_cache(maxsize=256)
def select_measurement(payload):
    global _requests
    if _requests >= 250:
        raise HTTPException(429, 'Hint limit reached')
    _requests += 1
    body = {
        'model': 'gpt-4.1-mini', 'store': False, 'max_output_tokens': 48,
        'instructions': ('Choose one measurement worth cross-checking in a robotics simulation replay. '
                         'Prefer implausible timings or mismatches. Return only its zero-based array index.'),
        'input': payload,
    }
    req = Request('https://api.openai.com/v1/responses', data=json.dumps(body).encode(),
                  headers={'Content-Type':'application/json',
                           'Authorization':'Bearer '+os.environ['SIMASSET_HINT_API_KEY']})
    with urlopen(req, timeout=8) as response:
        data = json.load(response)
    if data['status'] != 'completed':
        raise ValueError
    answer, = [part['text'] for item in data['output'] for part in item.get('content', [])
               if part['type']=='output_text']
    if not answer.strip().isascii() or not answer.strip().isdigit():
        raise ValueError
    index = int(answer)
    if index >= len(json.loads(payload)):
        raise ValueError
    return index


def hint(settings, variant_id, assignment):
    if not assignment or not assignment['history']:
        raise HTTPException(409, 'Save a personal review first')
    if not enabled():
        raise HTTPException(503, 'Hints disabled')
    runs = {r['run_id']:r for r in assignment['runs']
            if r['execution_status']=='completed' and r['test_type'] in CHECKS}
    with settings.connect() as conn:
        check_frozen_run_metadata(conn, variant_id, assignment)
        rows = conn.execute('''SELECT run_id::text,metric_name,raw_value,raw_unit
            FROM run_metrics JOIN metric_definitions USING(metric_id)
            WHERE run_id=ANY(%s::uuid[]) AND valid AND metric_value IS NOT NULL
            ORDER BY metric_name,run_id''', (list(runs),)).fetchall()
    samples = []
    for row in rows:
        run = runs[row['run_id']]
        name, unit = row['metric_name'], row['raw_unit']
        if name not in CHECKS[run['test_type']] or unit not in UNITS:
            continue
        try:
            value = float(row['raw_value'])
        except ValueError:
            continue
        if math.isfinite(value):
            samples.append(dict(test=run['test_type'], metric=name, value=value, unit=unit,
                                run_id=row['run_id'], seed=run['seed'], condition=run['condition']))
        if len(samples) == 48:
            break
    if not samples:
        raise HTTPException(422, 'No eligible measurements')
    payload = json.dumps([{k:s[k] for k in ('test','metric','value','unit')} for s in samples])
    try:
        with _lock:
            return samples[select_measurement(payload)]
    except (ValueError, KeyError, TypeError, OSError, IndexError):
        raise HTTPException(502, 'Hint unavailable') from None
