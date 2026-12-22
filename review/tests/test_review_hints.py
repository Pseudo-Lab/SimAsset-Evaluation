import json
import pytest
from test_independent_reviews import case, submit, open_round
from test_reviewer_session import client, ROSTER, choose, B
from simasset_review.reviewers import configure
from simasset_review import review_hints as hints


def test_private_opt_in_hint(case, database, client, monkeypatch):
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
    assert client.post(url, headers=me).status_code == 503
    monkeypatch.setenv('SIMASSET_AI_HINTS','1')
    monkeypatch.setenv('SIMASSET_HINT_API_KEY','mock')
    assert client.post(url, headers=other).status_code == 409
    before = client.get(path,headers=me).json()
    assert not calls
    result = client.post(url,headers=me)
    assert result.status_code==200, result.text
    assert result.headers['cache-control']=='no-store'
    assert result.json()['run_id']==run['run_id']
    assert calls==[[{'test':'incline','metric':'peak_pen','value':1.25,'unit':'mm'}]]
    assert client.get(path,headers=me).json()==before


@pytest.mark.parametrize('text',['fail', '-1', '1', '0', '0.1'])
def test_only_allow_evidence_index(text, monkeypatch):
    from io import BytesIO
    hints.select_measurement.cache_clear()
    monkeypatch.setenv('SIMASSET_HINT_API_KEY','mock')
    monkeypatch.setattr(hints,'_requests',0)
    def fake(req,timeout):
        assert json.loads(req.data)['store'] is False
        return BytesIO(json.dumps({'status':'completed','output':[{'content':[
            {'type':'output_text','text':text}]}]}).encode())
    monkeypatch.setattr(hints,'urlopen',fake)
    if text=='0':
        assert hints.select_measurement('[{}]')==0
    else:
        with pytest.raises(ValueError):
            hints.select_measurement('[{}]')
    hints.select_measurement.cache_clear()
