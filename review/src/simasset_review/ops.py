"""Operator page: roster, round setup and round status over the same functions the CLI uses.

Writes go through reviewers.configure and independent_reviews.apply_round/close_round,
so the page and the CLI share every check. No table of its own.
"""
from .independent_reviews import has_decision_schema
from .reviewers import enabled


def read_operations(settings):
    """Roster, imported batches and per-round progress. Counts only, never an opinion."""
    with settings.connect() as conn:
        if not has_decision_schema(conn):
            return {'ready': False}
        reviewers = conn.execute('SELECT reviewer_id,name,active FROM reviewers ORDER BY reviewer_id').fetchall()
        namespaces = conn.execute('''SELECT source_namespace AS namespace, count(*) AS runs, max(imported_at) AS imported_at
            FROM test_runs GROUP BY 1 ORDER BY max(imported_at) DESC''').fetchall()
        rounds = conn.execute('''SELECT r.round_id, r.source_namespace, r.rubric_version, r.opened_at, r.closed_at,
              r.publication_held,
              (SELECT count(*) FROM asset_review_targets t WHERE t.round_id=r.round_id) AS targets,
              (SELECT count(*) FROM asset_review_assignments a WHERE a.round_id=r.round_id) AS assignments,
              (SELECT count(*) FROM asset_review_assignments a WHERE a.round_id=r.round_id AND EXISTS (
                 SELECT 1 FROM personal_asset_reviews p WHERE p.round_id=a.round_id
                   AND p.variant_id=a.variant_id AND p.reviewer_id=a.reviewer_id)) AS submitted,
              (SELECT count(*) FROM asset_review_publications p WHERE p.round_id=r.round_id) AS published,
              (SELECT count(*) FROM asset_review_decisions d WHERE d.round_id=r.round_id) AS decided
            FROM asset_review_rounds r ORDER BY r.opened_at DESC, r.round_id''').fetchall()
        progress = conn.execute('''SELECT a.round_id, a.reviewer_id, count(*) AS assigned,
              count(*) FILTER (WHERE EXISTS (SELECT 1 FROM personal_asset_reviews p WHERE p.round_id=a.round_id
                AND p.variant_id=a.variant_id AND p.reviewer_id=a.reviewer_id)) AS submitted
            FROM asset_review_assignments a GROUP BY 1,2 ORDER BY 1,2''').fetchall()
        on = enabled(conn)
    by_round = {}
    for row in progress:
        by_round.setdefault(row['round_id'], []).append(
            {k: row[k] for k in ('reviewer_id', 'assigned', 'submitted')})
    return {'ready': True, 'enabled': on, 'reviewers': reviewers, 'namespaces': namespaces,
            'rounds': [{**row, 'reviewers': by_round.get(row['round_id'], [])} for row in rounds]}
