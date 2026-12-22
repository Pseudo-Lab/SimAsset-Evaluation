import json
import pytest
from test_independent_reviews import case, submit, open_round
from simasset_review.independent_reviews import close_round, reopen_round
from test_reviewer_session import client, ROSTER, choose, B
from simasset_review.reviewers import configure
from simasset_review import review_hints as hints


def test_closed_opt_in_assessment(case, database, client, monkeypatch):
    variant, path, run, manifest = case
    configure(database, ROSTER)
    open_round(database, manifest)
    me = choose(client)
    other = choose(client, B, browser='2'*32)
    url = variant+'/review-hint?round_id='+manifest['round_id']
    calls = []
    def pick(payload):
        calls.append(json.loads(payload))
        return 0
    monkeypatch.setattr(hints, 'select_measurement', pick)
    monkeypatch.delenv('SIMASSET_AI_HINTS', raising=False)
    assert client.post(url, headers=me).status_code == 409
    submit(client, path, me, manifest, memo='private')
    assert client.post(url, headers=me).status_code == 409
    monkeypatch.setenv('SIMASSET_AI_HINTS','1')
    monkeypatch.setenv('SIMASSET_HINT_API_KEY','mock')
    assert client.post(url, headers=other).status_code == 409
    submit(client, path, other, manifest)
    assert client.post(url, headers=me).status_code == 409
    close_round(database, manifest['round_id'])
    assert 'hints_enabled' not in client.get(path, headers=me).json()['assignment']
    assert client.get(url.replace('review-hint','shared-review'),headers=me).json()['hints_enabled']
    before = client.get(path,headers=me).json()
    assert not calls
    result = client.post(url,headers=me)
    assert result.status_code==200, result.text
    assert result.json()['assessment']=='insufficient'
    assert result.headers['cache-control']=='no-store'
    assert result.json()['run_id']==run['run_id']
    assert calls==[[{'test':'incline','metric':'peak_pen','value':1.25,'unit':'mm'}]]
    assert client.get(path,headers=me).json()==before
    reopen_round(database, manifest['round_id'])
    assert client.post(url, headers=me).status_code == 409
    assert len(calls)==1


@pytest.mark.parametrize('text',['fail','0','{"index":-1}', '{"index":true}', '{"index":0,"assessment":"within"}',
                                 '{"index":"0"}', '{"index":"1"}'])
def test_only_allow_evidence_index(text, monkeypatch):
    from io import BytesIO
    hints.select_measurement.cache_clear()
    monkeypatch.setenv('SIMASSET_HINT_API_KEY','mock')
    monkeypatch.setattr(hints,'_requests',0)
    def fake(req,timeout):
        body = json.loads(req.data)
        assert body['store'] is False
        assert list(json.loads(body['input'])) == ['1']
        assert body['text']['format']['schema']['properties']['index']['enum'] == ['1']
        return BytesIO(json.dumps({'status':'completed','output':[{'content':[
            {'type':'output_text','text':text}]}]}).encode())
    monkeypatch.setattr(hints,'urlopen',fake)
    payload=json.dumps([dict(metric='settle_time_s',value=v,unit='s') for v in (0.202,8.01)])
    if text=='{"index":"1"}':
        assert hints.select_measurement(payload)==1
    else:
        with pytest.raises(ValueError):
            hints.select_measurement(payload)
    hints.select_measurement.cache_clear()


@pytest.mark.parametrize('value,unit,expected',[(8,'s','within'),(9,'s','exceeds'),(-1,'s','insufficient'),(7,'ms','insufficient')])
def test_numeric_scope(value,unit,expected):
    assert hints.assess(dict(metric='settle_time_s', value=value, unit=unit))==expected
