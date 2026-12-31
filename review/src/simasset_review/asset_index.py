"""Compact list data. Full run objects and media are requested only on selection."""
from .db import list_assets


def asset_index(settings, run_id=None):
    with settings.connect() as conn:
        rows = conn.execute("""
            SELECT c.variant_id,r.source_namespace,max(r.imported_at) AS imported_at,
                   count(*) AS runs,
                   count(*) FILTER (WHERE r.source_status='unsettled') AS unsettled,
                   count(*) FILTER (WHERE r.source_status='diverged') AS diverged,
                   count(*) FILTER (WHERE r.execution_status='skipped') AS skipped,
                   count(*) FILTER (WHERE r.execution_status='error') AS errors,
                   count(j.run_id) AS reviewed
            FROM test_runs r JOIN test_cases c USING(case_id)
            LEFT JOIN (SELECT DISTINCT run_id FROM v_current_judgments) j USING(run_id)
            GROUP BY c.variant_id,r.source_namespace
            ORDER BY max(r.imported_at) DESC,c.variant_id,r.source_namespace
        """).fetchall()
        target = conn.execute("""SELECT c.variant_id,r.source_namespace
            FROM test_runs r JOIN test_cases c USING(case_id) WHERE r.run_id=%s""",
            (run_id,)).fetchone() if run_id else None
    # Reuse the visibility policy. Never ship review text or evidence in the list response.
    summaries = []
    protected = set()
    for entry in list_assets(settings):
        if entry.get('independent_review') or entry.get('judgments_hidden'):
            protected.add(entry['variant_id'])
        item = {k: entry.get(k) for k in ('variant_id', 'asset', 'asset_version', 'judgment_id',
                 'outcome', 'reviewed_at', 'reviewer', 'judgments_hidden', 'independent_review')}
        if (entry.get('details') or {}).get('kind') == 'team_decision':
            item['details'] = {'kind': 'team_decision'}
        summaries.append(item)
    for group in rows:
        if group['variant_id'] in protected:
            group['reviewed'] = None
    return dict(groups=rows, assets=summaries, target=target)


def condition_index(settings, identifier=''):
    # Search metadata is separate from the hot path. Never send every run ID to the client.
    with settings.connect() as conn:
        if identifier:
            return conn.execute("""SELECT DISTINCT c.variant_id,r.source_namespace
                FROM test_runs r JOIN test_cases c USING(case_id)
                WHERE strpos(lower(r.source_run_id),lower(%s))>0 OR strpos(r.run_id::text,lower(%s))>0""",
                (identifier,identifier)).fetchall()
        return conn.execute("""
            SELECT c.variant_id,r.source_namespace,p.test_type,c.config->>'condition' AS condition,
                   r.raw_meta->>'kind' AS extra_kind, array_agg(DISTINCT r.seed) AS seeds,
                   CASE WHEN p.test_type='joint' THEN jsonb_build_object(
                      'joint',c.config->'joint','side',c.config->'side','start',c.config->'start',
                      'goal',c.config->'goal','unit',c.config->'unit','motion',r.raw_meta->'joint_motion')
                   END AS joint_target
            FROM test_runs r JOIN test_cases c USING(case_id) JOIN test_protocols p USING(protocol_id)
            GROUP BY 1,2,3,4,5,7
        """).fetchall()
