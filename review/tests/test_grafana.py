"""Exercise the shipped dashboard queries against real PostgreSQL fixtures."""
import json
import re
import importlib.util
from pathlib import Path

import pytest

from conftest import edit_csv, edit_meta
from simasset_review.rubrics import RUBRIC_FILE
from simasset_review.db import import_bundle, add_judgment, add_asset_judgment, list_runs


def test_english_dashboard_is_current_and_preserves_data_queries():
    root=Path(__file__).parents[1]
    spec=importlib.util.spec_from_file_location('grafana_languages',root/'scripts/build_grafana_languages.py')
    generator=importlib.util.module_from_spec(spec);spec.loader.exec_module(generator)
    source=json.loads((root/'grafana/dashboard.json').read_text())
    english=json.loads((root/'grafana/dashboard-en.json').read_text())
    assert english==generator.english_dashboard(source)
    assert english['uid']!=source['uid']

    def data_fields(value):
        if isinstance(value,dict):
            for key,item in value.items():
                if key in ('rawSql','datasource','transformations','matcher','gridPos'):
                    yield key,item
                else: yield from data_fields(item)
        elif isinstance(value,list):
            for item in value: yield from data_fields(item)
    assert list(data_fields(source))==list(data_fields(english))
    for dashboard,language in ((source,'ko'),(english,'en')):
        assert dashboard['links'][0]['url']==f'http://127.0.0.1:8765/?lang={language}'
        assert {link['title'] for link in dashboard['links']} >= {'한국어','English'}


def dashboard_queries():
    dashboard=json.loads((Path(__file__).parents[1]/'grafana/dashboard.json').read_text())
    def flatten(panels):
        for panel in panels:
            yield panel
            yield from flatten(panel.get('panels',[]))
    return {p['id']:select(p['targets'][0]['rawSql']) for p in flatten(dashboard['panels']) if p.get('targets')}


def select(sql,**chosen):
    """Fill the dashboard filters the way Grafana does; every option unless one is chosen."""
    rubrics=[r['rubric_id'] for r in json.loads(RUBRIC_FILE.read_text())['rubrics']]
    options={'state':['unreviewed','in_review','reviewed'],'source':['LIBERO','Palatial','Other'],
             'outcome':['pass','fail','inconclusive','none'],'rubric':[*rubrics,'none'],**chosen}
    for name,values in options.items():
        sql=sql.replace('${%s:sqlstring}'%name,','.join(f"'{v}'" for v in values))
    assert '${' not in sql
    return sql


def test_dashboard_counts_runs_and_keeps_versions_and_errors_separate(database,bundle,namespace):
    queries=dashboard_queries()
    asset='grafana-'+namespace
    edit_csv(bundle/'summary.csv',lambda rows:[r.update(asset_id=asset) for r in rows])
    with database.connect() as conn:
        before=sum(row['runs'] for row in conn.execute(queries[1]).fetchall())
    for suffix in ('one','two'):
        assert import_bundle(database,bundle,namespace+'-'+suffix,'fixture')['status']=='imported'
    edit_csv(bundle/'summary.csv',lambda rows:[r.update(asset_sha256='b'*64) for r in rows])
    assert import_bundle(database,bundle,namespace+'-three','fixture')['status']=='imported'
    edit_csv(bundle/'summary.csv',lambda rows:[r.update(status='missing_inertial') for r in rows])
    (bundle/'timeseries.csv').unlink()
    assert import_bundle(database,bundle,namespace+'-four','fixture')['status']=='imported'
    with database.connect() as conn:
        after=sum(row['runs'] for row in conn.execute(queries[1]).fetchall())
        coverage=[row for row in conn.execute(queries[3]).fetchall() if row['asset']==asset]
    # Four runs with several metrics each must still count as four executions.
    assert after-before==4
    groups={(row['asset_version'],row['execution_status']):(row['runs'],row['batches']) for row in coverage}
    assert groups=={('a'*64,'completed'):(2,2),('b'*64,'completed'):(1,1),('b'*64,'error'):(1,1)}


def test_overview_counts_runs_not_metrics_or_multiple_judgments(database,bundle,namespace):
    queries=dashboard_queries()
    with database.connect() as conn:
        before={key:conn.execute(queries[key]).fetchone() for key in (10,11,12,13)}
    asset='overview-'+namespace
    edit_csv(bundle/'summary.csv',lambda rows:[r.update(asset_id=asset) for r in rows])
    run=import_bundle(database,bundle,namespace,'fixture')['run_id']
    # Two criteria on one run must count as ONE reviewed run, not two assets.
    for criterion in ('stability','penetration'):
        add_judgment(database,run,{'reviewer':'Dashboard test','outcome':'inconclusive',
          'criterion_key':criterion,'protocol_version':'test-v1','rationale':'Visual regression fixture',
          'evidence_ids':[],'supersedes_judgment_id':None})
    with database.connect() as conn:
        after={key:conn.execute(queries[key]).fetchone() for key in (10,11,12,13)}
        for query in queries.values():
            conn.execute(query).fetchall()
    assert after[10]['runs']-before[10]['runs']==1
    assert after[11]['assets']-before[11]['assets']==1
    assert after[12]['errors']==before[12]['errors']
    assert after[13]['reviewed']-before[13]['reviewed']==1


def test_asset_compare_uses_protocol_units_rates_and_keeps_missing_values(database,bundle,namespace):
    dashboard=json.loads((Path(__file__).parents[1]/'grafana/asset-compare.json').read_text(encoding='utf-8'))
    variables={v['name']:v['query'] for v in dashboard['templating']['list']}
    queries={p['id']:p['targets'][0]['rawSql'] for p in dashboard['panels'] if p.get('targets')}
    # Grafana's reader role may only SELECT the granted views.
    for sql in [*variables.values(),*queries.values()]:
        assert set(re.findall(r'review\.(\w+)',sql))<={'v_run_metrics'}
    links=[link['url'] for panel in dashboard['panels'] for o in panel.get('fieldConfig',{}).get('overrides',[])
           for p in o['properties'] if p['id']=='links' for link in p['value']]
    assert links==['http://127.0.0.1:8765/?lang=ko#${__data.fields.run_id}']

    good,bad='compare-good-'+namespace,'compare-bad-'+namespace
    edit_csv(bundle/'summary.csv',lambda rows:[r.update(asset_id=good) for r in rows])
    import_bundle(database,bundle,namespace+'-good','fixture')
    def worse(rows):
        for r in rows:
            r.update(asset_id=bad)
            r.update(value={'peak_pen':'2.5','left_ramp':'0'}.get(r['metric'],r['value']))
    edit_csv(bundle/'summary.csv',worse)
    bad_run=import_bundle(database,bundle,namespace+'-bad','fixture')['run_id']
    # An errored run that never wrote a peak_pen row, unlike a NaN value.
    gap='compare-gap-'+namespace
    def without_peak_pen(rows):
        rows[:]=[dict(r,asset_id=gap,status='missing_inertial') for r in rows if r['metric']!='peak_pen']
    edit_csv(bundle/'summary.csv',without_peak_pen)
    import_bundle(database,bundle,namespace+'-gap','fixture')

    def run(sql,metric,scale='',condition="'ramp45deg'",protocol='미기록'):
        sql=sql.replace('${test}','incline').replace('${metric}',metric).replace('${scale}',scale)
        sql=sql.replace('${protocol:sqlstring}',"'"+protocol+"'")
        with database.connect() as conn: return conn.execute(sql.replace('${condition:sqlstring}',condition)).fetchall()
    def selected(sql,metric,**kw):
        scale=str(next(iter(run(variables['scale'],metric)[0].values())))
        return {r['에셋']:r for r in run(sql,metric,scale,**kw) if r['에셋'] in (good,bad,gap)}
    first=lambda sql,metric:next(iter(run(sql,metric)[0].values()))
    assert [first(variables['unit'],m) for m in ('peak_pen','left_ramp','accel_err_pct')]==['mm','1인 비율','%']

    # Stored SI values return in protocol units; 0/1 metrics become a rate, not a median.
    bars=selected(queries[2],'peak_pen')
    assert (bars[good]['대표값'],bars[bad]['대표값'])==(pytest.approx(1.25),pytest.approx(2.5))
    rates=selected(queries[2],'left_ramp')
    assert (rates[good]['대표값'],rates[bad]['대표값'])==(1,0)
    # A NaN result is counted as missing, never as 0.
    missing=selected(queries[3],'accel_err_pct')[good]
    assert (missing['전체 실행'],missing['값 있음'],missing['값 없음'],missing['최솟값'])==(1,0,1,None)
    # A run without the metric row still counts toward the total.
    absent=selected(queries[3],'peak_pen')[gap]
    assert (absent['전체 실행'],absent['값 있음'],absent['지표 미산출'],absent['오류·건너뜀'])==(1,0,1,1)
    assert selected(queries[3],'peak_pen')[good]['오류·건너뜀']==0
    assert 'ramp45deg' in [next(iter(r.values())) for r in run(variables['condition'],'')]
    assert selected(queries[2],'peak_pen',condition="'other'")=={}
    far=run(queries[4],'peak_pen',str(first(variables['scale'],'peak_pen')))
    assert bad_run in [str(r['run_id']) for r in far]


def test_asset_comparison_tables_show_long_variant_suffixes():
    dashboard = json.loads((Path(__file__).parents[1]/'grafana/asset-compare.json').read_text())
    panels = {panel['id']: panel for panel in dashboard['panels']}
    # Original and _sim inputs share a long prefix. Both tables must show the suffix.
    for panel_id in (3, 4):
        overrides = panels[panel_id]['fieldConfig']['overrides']
        asset = next(o for o in overrides if o['matcher'] == {'id': 'byName', 'options': '에셋'})
        assert any(p['id'] == 'custom.wrapText' and p['value'] is True for p in asset['properties'])


def test_comparison_filters_each_panel_and_single_value_metric_by_hash(database, bundle, namespace):
    dashboard = json.loads((Path(__file__).parents[1]/'grafana/asset-compare.json').read_text())
    variables = {v['name']: v for v in dashboard['templating']['list']}
    assert not variables['protocol']['multi'] and not variables['protocol']['includeAll']
    queries = {p['id']: p['targets'][0]['rawSql'] for p in dashboard['panels'] if p.get('targets')}
    asset = 'same-asset-' + namespace
    ids = {}
    for i, stamp in enumerate(['AAAABBBB', 'ccccdddd', None]):
        edit_meta(bundle/'meta.json', lambda m: m.update(common_hash=stamp))
        def update(rows):
            for row in rows:
                row['asset_id'] = asset
                if row['metric'] == 'peak_pen':
                    row['value'] = str(i + 1)
        edit_csv(bundle/'summary.csv', update)
        ids[(stamp or '미기록').lower()] = import_bundle(database, bundle, namespace+str(i), 'fixture')['run_id']
    assert {(r['common_hash'] or '미기록'):str(r['run_id']) for r in list_runs(database,asset=asset)} == ids

    with database.connect() as conn:
        def run(sql, protocol):
            sql = sql.replace('${test}', 'incline').replace('${metric}', 'peak_pen').replace('${scale}', '1000')
            sql = sql.replace('${condition:sqlstring}', "'ramp45deg'").replace('${protocol:sqlstring}', "'" + protocol + "'")
            return conn.execute(sql).fetchall()
        hashes = {next(iter(r.values())) for r in run(variables['protocol']['query'], '')}
        assert set(ids) <= hashes
        for i, (stamp, rid) in enumerate(ids.items()):
            choices = run(variables['metric']['query'], stamp)
            assert 'peak_pen' in {r['metric_name'] for r in choices}
            bars = [r for r in run(queries[2], stamp) if r['에셋'] == asset]
            assert len(bars) == 1 and bars[0]['대표값'] == pytest.approx(i + 1)
            distribution = [r for r in run(queries[3], stamp) if r['에셋'] == asset]
            assert len(distribution) == 1 and distribution[0]['전체 실행'] == 1
            links = {str(r['run_id']) for r in run(queries[4], stamp)}
            assert links.intersection(ids.values()) == {rid}


def test_asset_judgment_panel_lists_latest_asset_judgment(database,bundle,namespace):
    queries=dashboard_queries()
    asset='asset-panel-'+namespace
    edit_csv(bundle/'summary.csv',lambda rows:[r.update(asset_id=asset) for r in rows])
    run=import_bundle(database,bundle,namespace,'fixture')['run_id']
    add_judgment(database,run,{'reviewer':'Dashboard test','outcome':'fail','reasons':['penetration','motion'],
      'criterion_key':'overall','protocol_version':'test-v1','rationale':'','evidence_ids':[],
      'supersedes_judgment_id':None})
    with database.connect() as conn:
        variant=conn.execute('SELECT variant_id FROM v_asset_judgments WHERE asset=%s',(asset,)).fetchone()['variant_id']
    add_asset_judgment(database,variant,{'reviewer':'A','outcome':'pass','reasons':[],'memo':''})
    add_asset_judgment(database,variant,{'reviewer':'B','outcome':'inconclusive','reasons':['stability'],'memo':'',
      'latest_judgment_id':latest_asset_judgment(database,variant)})
    with database.connect() as conn:
        runs=[row for row in conn.execute(queries[2]).fetchall() if str(row['run_id'])==run]
        assets=[row for row in conn.execute(queries[5]).fetchall() if row['asset']==asset]
    assert [row['reasons'] for row in runs]==['penetration, motion']
    assert [(row['outcome'],row['reviewer'],row['reasons'],row['fail_runs'],row['unreviewed_runs']) for row in assets]==[
        ('inconclusive','B','stability',1,0)]


def latest_asset_judgment(database,variant):
    with database.connect() as conn:
        return conn.execute('SELECT judgment_id FROM v_asset_judgments WHERE variant_id=%s',(variant,)).fetchone()['judgment_id']
