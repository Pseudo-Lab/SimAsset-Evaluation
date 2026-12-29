"""Numeric comparisons for one run. Keep the two comparison axes independent."""
from collections import Counter
import math

from .bundle import TEXT_METRICS
from .run_context import run_context


ANCHOR = """
    SELECT r.run_id, r.seed, c.variant_id, p.protocol_id, p.test_type, p.protocol_version,
           p.metric_rules, r.source_namespace, r.origin, r.simulator, r.engine_version,
           r.repeat_index, r.raw_meta, c.config->>'condition' AS condition,
           c.config->>'material' AS material, c.config->>'common_version' AS common_version,
           nullif(lower(trim(c.config->>'common_hash')), '') AS common_hash
    FROM test_runs r JOIN test_cases c USING(case_id) JOIN test_protocols p USING(protocol_id)
    WHERE r.run_id = %s
"""

# The anchor is immutable. Fetch only the matching cross of assets and seeds, including
# runs with no measurements. Only approved categorical codes reach the response.
CANDIDATES = """
    SELECT r.run_id, c.variant_id, a.display_name AS asset, v.content_hash AS asset_version,
           r.seed, r.execution_status, r.source_status,
           d.metric_name, m.raw_value, m.raw_unit, m.valid, m.invalid_reason
    FROM test_runs r JOIN test_cases c USING(case_id)
    JOIN asset_variants v USING(variant_id) JOIN assets a USING(asset_id)
    LEFT JOIN run_metrics m USING(run_id)
    LEFT JOIN metric_definitions d ON d.metric_id = m.metric_id
        AND d.protocol_id = c.protocol_id AND d.calculation_version = %(protocol_version)s
    WHERE r.run_id = %(run_id)s OR (
        %(complete)s AND (r.seed = %(seed)s OR c.variant_id = %(variant_id)s)
        AND c.protocol_id = %(protocol_id)s
        AND r.source_namespace = %(source_namespace)s AND r.origin = %(origin)s
        AND r.simulator = %(simulator)s AND r.engine_version = %(engine_version)s
        AND r.repeat_index IS NOT DISTINCT FROM %(repeat_index)s
        AND c.config->>'condition' = %(condition)s
        AND c.config->>'material' IS NOT DISTINCT FROM %(material)s
        AND c.config->>'common_version' IS NOT DISTINCT FROM %(common_version)s
        AND nullif(lower(trim(c.config->>'common_hash')), '') IS NOT DISTINCT FROM %(common_hash)s
        AND r.raw_meta->>'variant' IS NOT DISTINCT FROM %(variant)s
        AND r.raw_meta->>'batch' IS NOT DISTINCT FROM %(batch)s
        AND r.raw_meta->>'conditions_sha256' IS NOT DISTINCT FROM %(conditions_sha256)s
        AND (CASE WHEN r.simulator = 'Isaac Sim' THEN r.raw_meta->>'physics_dt'
                  ELSE r.raw_meta->>'timestep' END)::double precision = %(physics_dt)s
    )
    ORDER BY a.display_name, c.variant_id, r.seed, r.run_id
"""


def measurement(row, metric, unit, ambiguous):
    status = row['execution_status']
    if ambiguous:
        status = 'ambiguous'
    elif row['source_status'] == 'diverged':
        status = 'error'
    elif status == 'completed':
        if metric is None:
            status = 'missing'
        elif metric['raw_unit'] != unit:
            status = 'unit_mismatch'
        elif not metric['valid']:
            status = 'missing' if metric['invalid_reason'] == 'source_missing_or_undefined' else 'invalid'
        else:
            try:
                value = float(metric['raw_value'])
            except (TypeError, ValueError):
                value = math.nan
            if math.isfinite(value) and (unit != 'bool' or value in (0, 1)):
                return {'status': 'ok', 'unit': unit, 'value': value}
            status = 'invalid'
    return {'status': status, 'unit': unit, 'value': None}


PICK_CODES = {
    'fail_phase': {'precheck', 'approach', 'close', 'lift', 'transport', 'place'},
    'fail_code': {f'F{i}' for i in range(7)},
}


def pick_code(metric, allowed):
    if metric and metric['valid'] and metric['raw_unit'] == '' and metric['raw_value'] in allowed:
        return metric['raw_value']
    return None


def physics(anchor, values):
    """Show the source of recorded properties without treating a required coefficient as measured."""
    result = {}
    asset = anchor.get('raw_meta', {}).get('asset')
    if isinstance(asset, dict):
        mass = asset.get('mass_kg')
        if type(mass) in (int, float) and math.isfinite(mass) and mass > 0:
            result['mass_kg'] = {'value': mass, 'unit': 'kg', 'source': 'meta.json · asset.mass_kg'}
        friction = asset.get('friction')
        if (isinstance(friction, list) and len(friction) == 3
                and all(type(x) in (int, float) and math.isfinite(x) and x >= 0 for x in friction)):
            result['friction'] = {'value': friction, 'unit': '', 'source': 'meta.json · asset.friction'}
    for name, unit in [('mass_kg', 'kg'), ('mu_applied', '')]:
        if anchor['metric_rules'].get(name) != unit:
            continue
        # Some skipped prechecks still record a mass. It is not a valid comparison sample.
        reading = measurement({'execution_status': 'completed', 'source_status': 'ok'},
                              values.get(name), unit, False)
        if reading['status'] == 'ok' and reading['value'] >= 0:
            result[name] = {'value': reading['value'], 'unit': unit, 'source': 'summary.csv · ' + name}
    return result


def seed_ranges(seeds, rules):
    ranges = {}
    for name, unit in rules.items():
        if unit == 'bool':
            continue
        cells = (row['metrics'][name] for row in seeds)
        values = [cell['value'] for cell in cells if cell['status'] == 'ok']
        ranges[name] = {'min': min(values, default=None), 'max': max(values, default=None),
                        'count': len(values), 'unit': unit}
    return ranges


def comparison(anchor, rows, scope):
    rules = {name: unit for name, unit in anchor['metric_rules'].items()
             if name not in TEXT_METRICS and name != 'none'
             and not (anchor.get('protocol_version', '').startswith('isaac-extra-') and unit == '')}
    runs = {}
    fields = ('run_id', 'variant_id', 'asset', 'asset_version', 'seed', 'execution_status', 'source_status')
    for row in rows:
        if row['run_id'] not in runs:
            runs[row['run_id']] = {key: row[key] for key in fields} | {'metrics': {}}
        if row['metric_name'] in rules or (anchor.get('test_type') == 'pick' and row['metric_name'] in PICK_CODES):
            runs[row['run_id']]['metrics'][row['metric_name']] = row
    properties = physics(anchor, runs[anchor['run_id']]['metrics'])
    duplicates = Counter((run['variant_id'], run['seed']) for run in runs.values())
    assets, seeds = [], []
    for run in runs.values():
        ambiguous = duplicates[run['variant_id'], run['seed']] > 1
        values = run['metrics']
        if anchor.get('test_type') == 'pick':
            for name, allowed in PICK_CODES.items():
                run[name] = pick_code(values.get(name), allowed)
        run['metrics'] = {name: measurement(run, values.get(name), unit, ambiguous)
                          for name, unit in rules.items()}
        if run['seed'] == anchor['seed']:
            assets.append(run)
        if run['variant_id'] == anchor['variant_id']:
            seeds.append(run)
    return {'run_id': anchor['run_id'], 'scope': scope, 'assets': assets, 'seeds': seeds,
            'physics': properties, 'ranges': seed_ranges(seeds, rules),
            'metrics': [{'metric_name': name, 'unit': unit} for name, unit in sorted(rules.items())]}


def cohort(settings, run_id):
    with settings.connect() as conn:
        anchor = conn.execute(ANCHOR, (run_id,)).fetchone()
        if not anchor:
            return None
        meta = anchor['raw_meta']
        context = run_context(anchor['simulator'], meta, anchor['repeat_index'], anchor['protocol_version'])
        scope = {key: anchor[key] for key in ('test_type', 'condition', 'protocol_version', 'common_hash',
                                             'common_version', 'source_namespace', 'seed', 'origin', 'material')}
        scope.update(context, engine_version=anchor['engine_version'])
        scope['complete'] = bool(scope['condition'] and scope['common_hash'] and scope['engine']
                                 and scope['physics_dt'])
        params = anchor | {'complete': scope['complete'], 'physics_dt': scope['physics_dt'],
                           'variant': meta.get('variant'), 'batch': meta.get('batch'),
                           'conditions_sha256': meta.get('conditions_sha256')}
        return comparison(anchor, conn.execute(CANDIDATES, params), scope)
