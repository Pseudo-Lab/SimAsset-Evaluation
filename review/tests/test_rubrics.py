"""The rubric file, its document, the dashboard and the DB must describe the same rubrics."""
import json
from pathlib import Path

import pytest

from simasset_review.db import initialize
from simasset_review.independent_reviews import close_round
from simasset_review.rubrics import RUBRIC_FILE, tag_judgments
from test_grafana import dashboard_queries, select
from test_independent_reviews import case, open_round, submit
from test_reviewer_session import client
from test_shared_reviews import database, selected
from test_team_decisions import payload, recorder_manifest, save, state

RUBRICS = json.loads(RUBRIC_FILE.read_text(encoding='utf-8'))
ROOT = Path(__file__).parents[1]


def raw_dashboard():
    dashboard = json.loads((ROOT/'grafana/dashboard.json').read_text(encoding='utf-8'))
    return dashboard, {panel['id']: panel for panel in dashboard['panels']}


def test_document_and_dashboard_show_every_rubric():
    document = (ROOT.parent/'docs/에셋-판정-루브릭.md').read_text(encoding='utf-8')
    overrides = {o['matcher']['options']: {p['id']: p['value'] for p in o['properties']}
                 for o in raw_dashboard()[1][56]['fieldConfig']['overrides']}
    for r in RUBRICS['rubrics']:
        assert f"| {r['name']} | {r['category']} | {r['criterion']} | {r['threshold']} | {r['tests']} |" in document
        assert overrides[r['rubric_id']]['displayName'] == r['name']
        assert f" AS {r['rubric_id']}," in raw_dashboard()[1][56]['targets'][0]['rawSql']


def test_every_dashboard_query_follows_the_filters():
    dashboard, panels = raw_dashboard()
    queries = [p['targets'][0]['rawSql'] for panel in dashboard['panels']
               for p in [panel, *panel.get('panels', [])] if p.get('targets')]
    for sql in queries:
        assert all('${%s:sqlstring}' % name in sql for name in ('state', 'source', 'outcome', 'rubric'))
    [review_state] = [v for v in dashboard['templating']['list'] if v['name'] == 'state']
    assert review_state['current']['value'] == ['in_review', 'reviewed']   # unreviewed starts hidden


def test_source_and_state_counts_add_up_under_any_filter(database, client, case):
    panels = raw_dashboard()[1]
    with database.connect() as conn:
        everything = conn.execute('SELECT count(*) AS n FROM asset_variants').fetchone()['n']
        for chosen in (['unreviewed', 'in_review', 'reviewed'], ['in_review', 'reviewed'], ['unreviewed']):
            count = lambda panel: conn.execute(select(panels[panel]['targets'][0]['rawSql'], state=chosen)).fetchall()
            total = count(49)[0]['assets']
            assert total == sum(count(panel)[0]['assets'] for panel in (50, 51, 58))
            assert total == sum(row[key] or 0 for row in count(54) for key in ('pass', 'fail', 'inconclusive', 'none'))
            assert total == everything or len(chosen) < 3
            assert count(58)[0]['assets'] == 0 or 'unreviewed' in chosen


def test_tags_drive_the_dashboard_without_changing_the_decision(database, client, case, selected, tmp_path):
    variant, personal, run, initial = case
    alice, bob, _ = selected
    manifest = recorder_manifest(initial)
    mine = lambda rows: [row for row in rows if row['asset'] == run['asset']]

    def rows(panel, **chosen):
        with database.connect() as conn:
            sql = raw_dashboard()[1][panel]['targets'][0]['rawSql']
            return mine(conn.execute(select(sql, **chosen)).fetchall())

    assert rows(56, state=['unreviewed']) and not rows(56, state=['in_review', 'reviewed'])
    open_round(database, manifest)
    assert rows(56, state=['in_review']) and rows(3, state=['in_review']) and not rows(3, state=['reviewed'])
    submit(client, personal, alice, manifest)
    submit(client, personal, bob, manifest, outcome='fail', reasons=['motion'])
    close_round(database, manifest['round_id'])
    path = tmp_path/'tags.json'

    def tag(rubrics, **kwargs):
        path.write_text(json.dumps({'rubric_version': RUBRICS['rubric_version'], 'round_id': manifest['round_id'],
                                    'tags': {run['variant_id']: rubrics}}), encoding='utf-8')
        return tag_judgments(database, path, **kwargs)

    with pytest.raises(ValueError, match='팀 결론이 없습니다'):
        tag(['not_settling'])
    ready = state(client, variant, manifest, bob)
    assert [r['rubric_id'] for r in ready['rubrics']] == [r['rubric_id'] for r in RUBRICS['rubrics']]   # reference list
    evidence = [run['artifacts'][0]['artifact_id']]
    save(client, variant, bob, payload(manifest, ready, outcome='fail', evidence_ids=evidence))
    before = client.get(variant).json()['summary']
    for wrong in ([], ['mass_only'], ['no-such-rubric'], ['not_settling', 'not_settling']):
        with pytest.raises(ValueError):
            tag(wrong)
    assert tag(['not_settling'], check_only=True) == 1
    assert rows(56)[0]['not_settling'] is None
    tag(['penetration'])
    tag(['not_settling', 'penetration'])   # replaces, never accumulates
    initialize(database)                   # reloading the file keeps the links

    [row] = rows(56, state=['reviewed'], outcome=['fail'], rubric=['not_settling'])
    assert (row['not_settling'], row['penetration'], row['axis_deviation']) == (1, 1, None)
    assert not rows(56, rubric=['axis_deviation']) and not rows(3, rubric=['none'])
    assert rows(3, rubric=['penetration']) and not rows(3, outcome=['pass'])
    names = {r['rubric_id']: r['name'] for r in RUBRICS['rubrics']}
    assert rows(5)[0]['rubrics'] == f"{names['not_settling']}, {names['penetration']}"
    assert client.get(variant).json()['summary'] == before
    shown = [names['not_settling'], names['penetration']]
    assert client.get(variant).json()['history'][0]['rubrics'] == shown
    assert state(client, variant, manifest, alice)['decision']['rubrics'] == shown

    with database.connect() as conn:
        counts = {r['name']: r['assets'] for r in conn.execute(dashboard_queries()[57]).fetchall()}
        assert counts[names['penetration']] >= 1
        conn.execute('UPDATE asset_review_rounds SET closed_at=NULL WHERE round_id=%s', (manifest['round_id'],))
        [hidden] = conn.execute('SELECT * FROM v_asset_reviews WHERE variant_id=%s', (run['variant_id'],)).fetchall()
        assert hidden['review_state'] == 'in_review' and hidden['outcome'] is None and hidden['rubrics'] == []
        conn.rollback()
