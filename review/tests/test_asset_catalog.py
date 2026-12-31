import hashlib
import json
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from simasset_review.asset_catalog import collect, measured, register_catalog


def test_catalog_keeps_zero_converts_millimetres_only_once_and_ignores_missing_values():
    row = dict(metrics=[
        dict(metric_name='mass_kg', metric_value=0, valid=True, unit='kg'),
        dict(metric_name='bbox_diag_mm', metric_value=.160076, valid=True, unit='m'),
        dict(metric_name='mass_kg', metric_value=7, valid=False, unit='kg'),
        dict(metric_name='mass_kg', metric_value=20, valid=True, unit='g'),
    ], raw_meta=dict(material=dict(thickness_m=.0005, youngs_pa=1000000, friction=0)))
    result = measured(row)
    assert result == pytest.approx(dict(mass=0, diagonal=160.076, thickness_m=.5, youngs_pa=1, friction=0))
    row['metrics'][1].update(unit='mm',metric_value=50)
    assert measured(row)['diagonal']==50
    assert measured({'raw_meta':dict(material={'density':float('nan'), 'friction':False})})=={}


def test_catalog_never_uses_alias_to_merge_files_or_returns_judgments():
    row=dict(asset='cup',asset_version='a',variant_id='A',run_id='r',simulator='MuJoCo',test_type='drop',
             source_namespace='sample',reviewer='name',details={'memo':'hidden'},
             metrics=[dict(metric_name='mass_kg', metric_value=2, valid=True, unit='kg')])
    grouped={}
    collect(grouped,row)
    collect(grouped,dict(row,variant_id='B',asset_version='b'))
    collect(grouped,dict(row,run_id='r2',metrics=[dict(row['metrics'][0],metric_value=3)]))
    assert len(grouped)==2
    assert grouped['A']['fields']['mass']==dict(low=2,high=3,n=2,run='r')
    assert 'hidden' not in json.dumps(grouped) and 'reviewer' not in json.dumps(grouped)
    with pytest.raises(ValueError):
        collect(grouped,dict(row,asset_version='b'))


def test_catalog_cover_is_allowlisted_and_verified(tmp_path,monkeypatch):
    key=str(uuid4())
    (tmp_path/'inventory.json').write_text(json.dumps({key:{'cover_sha':hashlib.sha256(b'photo').hexdigest()}}))
    image=tmp_path/(key+'.jpg')
    image.write_bytes(b'photo')
    monkeypatch.setenv('SIMASSET_CATALOG_SNAPSHOT',str(tmp_path))
    app=FastAPI()
    register_catalog(app,None,'/static/v-test')
    client=TestClient(app)
    assert '/static/v-test/catalog.mjs' in client.get('/catalog').text
    assert client.get('/api/catalog/'+key+'/cover').content==b'photo'
    image.write_bytes(b'other')
    assert client.get('/api/catalog/'+key+'/cover').status_code==409
    assert client.get('/api/catalog/'+str(uuid4())+'/cover').status_code==404


def test_gallery_cards_are_summary_only_and_match_the_selected_asset(database, namespace, bundle):
    from simasset_review.db import import_bundle
    app = FastAPI()
    register_catalog(app, database, '/static/v-test')
    client = TestClient(app)
    import_bundle(database, bundle, namespace, 'fixture')
    cards = client.get('/api/catalog?cards=true').json()
    assert cards
    for card in cards:
        detail, = client.get('/api/catalog', params={'variant_id': card['id']}).json()
        for key in ('name', 'version', 'groups', 'engines', 'tests', 'kinds'):
            assert card[key] == detail[key]
        for key, span in card['fields'].items():
            assert set(span) == {'low', 'high'}
            assert span == {k: detail['fields'][key][k] for k in span}
        assert not {'cover_run', 'usd', 'case_path'} & card.keys()
