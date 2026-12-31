"""Read-only asset inventory. No judgments, reviewer names or storage URIs."""
from collections import Counter
from pathlib import Path
from uuid import UUID
import hashlib
import json
import math
import os

from fastapi import HTTPException
from fastapi.responses import HTMLResponse, Response


def measured(row):
    """Use canonical values only, never the unit suggested by a column name."""
    result = {}
    for m in row.get('metrics') or []:
        if not m.get('valid'):
            continue
        v = m.get('metric_value')
        if type(v) not in (float, int) or not math.isfinite(v):
            continue
        key = (m.get('metric_name'), m.get('unit'))
        if key == ('mass_kg', 'kg'):
            result['mass'] = v
        if key in (('bbox_diag_mm', 'm'), ('bbox_diag_mm', 'mm')):
            result['diagonal'] = v * (1000 if key[1] == 'm' else 1)
    material = (row.get('raw_meta') or {}).get('material')
    if isinstance(material, dict):
        for name, factor in [('density', 1), ('friction', 1), ('poisson', 1),
                             ('thickness_m', 1000), ('youngs_pa', 1e-6)]:
            v = material.get(name)
            if type(v) in (float, int) and math.isfinite(v):
                result[name] = v * factor
    return result


def collect(items, row):
    if row.get('variant_id') is None:
        return
    key = str(row['variant_id'])
    asset = items.setdefault(key, dict(id=key, name=row['asset'], version=row.get('asset_version'),
                                      tests=Counter(), fields={}, engines=[], groups=[], kinds=[]))
    if asset['version'] != row.get('asset_version') or asset['name'] != row['asset']:
        raise ValueError('Asset identity mismatch')
    asset['tests'][row['test_type']] += 1
    for field, value in [('groups', row['source_namespace']), ('engines', row['simulator']),
                         ('kinds', (row.get('raw_meta') or {}).get('kind'))]:
        if value and value not in asset[field]:
            asset[field].append(value)
    if row.get('clip') and not asset.get('clip'):
        asset.update(clip=str(row['clip']), cover_run=str(row['run_id']))
    for name, value in measured(row).items():
        values = asset['fields'].setdefault(name, dict(low=value, high=value, n=0, run=str(row['run_id'])))
        values.update(low=min(values['low'], value), high=max(values['high'], value), n=values['n']+1)


def inventory(settings, variant_id=None):
    grouped = {}
    with settings.connect() as conn:
        rows = conn.execute("""
            SELECT r.run_id, c.variant_id, a.display_name AS asset, av.content_hash AS asset_version,
                   r.source_namespace, r.simulator, p.test_type,
                   jsonb_build_object('material',r.raw_meta->'material','kind',r.raw_meta->'kind') AS raw_meta,
                   (SELECT ar.artifact_id FROM run_artifacts ar WHERE ar.run_id=r.run_id
                    AND ar.artifact_type='video' AND ar.filename='clip_visual.mp4' LIMIT 1) AS clip,
                   (SELECT jsonb_agg(jsonb_build_object('metric_name',d.metric_name,'unit',d.unit,
                      'metric_value',m.metric_value,'valid',m.valid))
                    FROM run_metrics m JOIN metric_definitions d USING(metric_id)
                    WHERE m.run_id=r.run_id AND d.metric_name IN ('mass_kg','bbox_diag_mm')) AS metrics
            FROM test_runs r JOIN test_cases c USING(case_id)
            JOIN asset_variants av USING(variant_id) JOIN assets a USING(asset_id)
            JOIN test_protocols p USING(protocol_id)
            WHERE (%s::uuid IS NULL OR c.variant_id=%s)
            ORDER BY (p.test_type='settle') DESC, r.seed, r.run_id
        """, (variant_id, variant_id))
        for row in rows:
            collect(grouped, row)
    return grouped


def card_summary(item):
    # Keep all search aliases but only the measurement displayed on the card.
    card = {k: item[k] for k in ('id', 'name', 'version', 'groups', 'tests', 'engines',
                                 'kinds', 'clip', 'archive', 'rank') if k in item}
    if item.get('cover_sha'):
        card['cover_sha'] = True
    card['short_id'] = (item.get('usd') or {}).get('short_id')
    card['fields'] = {}
    for key in ('mass', 'thickness_m'):
        if key in item['fields']:
            card['fields'][key] = {n: item['fields'][key][n] for n in ('low', 'high')}
            break
    return card


def card_inventory(settings):
    # Aggregate at the DB. Avoid per-run property maps, full provenance and per-run video queries.
    cards = {}
    with settings.connect() as conn:
        rows = conn.execute("""
            WITH compact AS (
                SELECT c.variant_id, r.source_namespace, r.simulator, p.test_type, r.seed, r.run_id,
                       r.raw_meta->>'kind' AS kind,
                       CASE WHEN jsonb_typeof(r.raw_meta#>'{material,thickness_m}')='number'
                            THEN (r.raw_meta#>>'{material,thickness_m}')::float8 END AS thickness,
                       mass.value, clip.artifact_id
                FROM test_runs r JOIN test_cases c USING(case_id) JOIN test_protocols p USING(protocol_id)
                LEFT JOIN (SELECT m.run_id,m.metric_value AS value FROM run_metrics m
                    JOIN metric_definitions d USING(metric_id)
                    WHERE m.valid AND d.metric_name='mass_kg' AND d.unit='kg'
                      AND m.metric_value BETWEEN '-1.7976931348623157e308'::float8 AND '1.7976931348623157e308'::float8
                ) mass ON mass.run_id=r.run_id
                LEFT JOIN (SELECT DISTINCT ON (run_id) run_id,artifact_id FROM run_artifacts
                    WHERE artifact_type='video' AND filename='clip_visual.mp4'
                    ORDER BY run_id, artifact_id) clip ON clip.run_id=r.run_id
            ), grouped AS (
                SELECT variant_id, source_namespace, simulator, test_type, kind, count(DISTINCT run_id) AS n,
                       min(value) AS min_mass, max(value) AS max_mass,
                       min(thickness) AS min_t, max(thickness) AS max_t,
                       min(seed) AS sample_seed, (array_agg(run_id ORDER BY seed,run_id))[1] AS sample_id,
                       (array_agg(artifact_id ORDER BY seed,run_id) FILTER(WHERE artifact_id IS NOT NULL))[1] AS clip,
                       (array_agg(seed ORDER BY seed,run_id) FILTER(WHERE artifact_id IS NOT NULL))[1] AS clip_seed,
                       (array_agg(run_id ORDER BY seed,run_id) FILTER(WHERE artifact_id IS NOT NULL))[1] AS clip_run
                FROM compact GROUP BY variant_id,source_namespace,simulator,test_type,kind
            )
            SELECT g.*, a.display_name, av.content_hash FROM grouped g
            JOIN asset_variants av USING(variant_id) JOIN assets a USING(asset_id)
            ORDER BY (test_type='settle') DESC,sample_seed,sample_id
        """)
        for r in rows:
            key = str(r['variant_id'])
            card = cards.setdefault(key, dict(id=key, name=r['display_name'], version=r['content_hash'],
                                              groups=[], engines=[], kinds=[], tests=Counter(), fields={}))
            card['tests'][r['test_type']] += r['n']
            for prop, field in [('groups', 'source_namespace'), ('engines', 'simulator'), ('kinds', 'kind')]:
                if r[field] and r[field] not in card[prop]:
                    card[prop].append(r[field])
            for name, suffix, factor in [('mass', 'mass', 1), ('thickness_m', 't', 1000)]:
                if r['min_'+suffix] is not None:
                    low, high = (r[prefix+suffix] * factor for prefix in ('min_', 'max_'))
                    span = card['fields'].setdefault(name, dict(low=low, high=high))
                    span.update(low=min(span['low'], low), high=max(span['high'], high))
            if r['clip']:
                order = (r['test_type'] != 'settle', r['clip_seed'], str(r['clip_run']))
                if '_order' not in card or order < card['_order']:
                    card.update(clip=str(r['clip']), _order=order)
    return cards


def register_catalog(app, settings, static_path):
    html = (Path(__file__).parent/'static/catalog.html').read_text(encoding='utf8')
    root = os.getenv('SIMASSET_CATALOG_SNAPSHOT')
    # Optional precomputed, judgment-free projection. The original archive is never served.
    featured = os.getenv('SIMASSET_CATALOG_FEATURED', '').split(',')
    archived = {}
    if root:
        archived = json.loads((Path(root)/'inventory.json').read_text(encoding='utf8'))

    @app.get('/catalog', include_in_schema=False)
    def catalog_page():
        return HTMLResponse(html.replace('"/static/', f'"{static_path}/'), headers={'Cache-Control':'no-store'})

    @app.get('/api/catalog')
    def catalog(variant_id: UUID | None = None, cards: bool = False):
        live = card_inventory(settings) if cards and not variant_id else inventory(settings, variant_id)
        if variant_id:
            item = live.get(str(variant_id)) or archived.get(str(variant_id))
            return [item] if item else []
        records = [*live.values(), *(r for uid, r in archived.items() if uid not in live)]
        if cards:
            records = [card_summary(r) for r in records]
        return [dict(r, rank=featured.index(r['name'])) if r['name'] in featured else r
                for r in records]

    @app.get('/api/catalog/{uid}/cover')
    def cover(uid: UUID):
        digest = archived.get(str(uid), {}).get('cover_sha')
        if not digest:
            raise HTTPException(404)
        image = Path(root)/f'{uid}.jpg'
        if image.is_symlink() or not image.is_file():
            raise HTTPException(404)
        data = image.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise HTTPException(409)
        return Response(data, media_type='image/jpeg', headers={'Cache-Control':'private, no-cache'})
