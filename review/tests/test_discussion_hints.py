from copy import deepcopy
from io import BytesIO
import json
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from simasset_review import api, review_hints
from simasset_review.db import Settings


@pytest.fixture
def setup(monkeypatch, tmp_path):
    variant, artifact = str(uuid4()), str(uuid4())
    point = {'run_id': 'secret-run', 'artifact_id': artifact, 'seconds': 0}
    shared = {
        'asset': 'secret-asset', 'outcomes': {'fail': 1, 'pass': 1},
        'runs': [{'run_id': point['run_id'], 'test_type': 'pick', 'artifacts': [
            {'artifact_id': artifact, 'filename': 'secret-path', 'references': [{'seconds': 0}]}]}],
        'opinions': [
            {'reviewer_id': 'a', 'reviewer_name': 'secret-name', 'memo': 'secret-memo 관통 없음',
             'outcome': 'pass', 'evidence_points': [point]},
            {'reviewer_id': 'b', 'reviewer_name': 'secret-name2', 'memo': '떨림', 'outcome': 'fail'}],
    }
    sent = []

    def send(request, timeout):
        sent.append(json.loads(request.data))
        text = json.dumps({'focus': 'penetration'})
        return BytesIO(json.dumps({'status': 'completed', 'output': [
            {'content': [{'type': 'output_text', 'text': text}]}]}).encode())

    monkeypatch.setenv('SIMASSET_AI_HINTS', '1')
    monkeypatch.setenv('SIMASSET_HINT_API_KEY', 'mock')
    monkeypatch.setattr(review_hints, '_requests', 0)
    monkeypatch.setattr(review_hints, 'urlopen', send)
    monkeypatch.setattr(api, 'read_shared_detail', lambda *_: deepcopy(shared))
    client = TestClient(api.create_app(Settings(tmp_path, '')))
    url = f'/api/variants/{variant}/discussion-hint?round_id=test'
    return client, url, shared, artifact, sent


def test_only_controlled_tags_and_adopted_tests(setup):
    client, url, shared, artifact, sent = setup
    assert client.get(url.replace('discussion-hint', 'shared-review')).status_code == 200
    assert not sent
    answer = client.post(url, json={'adopted': [artifact], 'lang': 'en'}).json()
    assert answer['status'] == 'ok' and 'pick' in answer['draft']
    assert 'negation' in answer['differences'] and 'penetration' in answer['question']
    payload = json.loads(sent[0]['input'])
    assert payload['adopted_tests'] == ['pick']
    assert payload['different_topics'] and any(row['negation_ambiguous'] for row in payload['observations'])
    assert not any(term in sent[0]['input'] for term in ('secret', artifact, 'pass', 'fail'))
    assert client.post(url, json={'adopted': []}).json()['draft'] == ''


def test_reject_unpublished_unauthorized_and_unknown_evidence(setup, monkeypatch):
    client, url, shared, artifact, sent = setup
    assert client.post(url, json={'adopted': [str(uuid4())]}).status_code == 409
    assert client.post(url, json={'adopted': [], 'memo': 'extra'}).status_code == 422
    shared['opinions'][0]['reviewer_name'] = ''
    assert client.post(url, json={'adopted': []}).status_code == 409

    def unauthorized(*args):
        raise api.InvalidSession

    monkeypatch.setattr(api, 'read_shared_detail', unauthorized)
    assert client.post(url, json={'adopted': []}).status_code == 403
    assert not sent


def test_blank_memo_is_not_a_difference_and_only_chosen_tests_enter_draft(setup):
    client, url, shared, artifact, sent = setup
    shared['opinions'][0]['memo'] = '무게 때문에 표면에 파고드는지 확인'
    shared['opinions'][1]['memo'] = ''
    second = str(uuid4())
    shared['runs'].append({'run_id': 'other', 'test_type': 'drop', 'artifacts': [
        {'artifact_id': second, 'references': [{'seconds': 0}]}]})
    shared['opinions'][1]['evidence_points'] = [{'run_id': 'other', 'artifact_id': second, 'seconds': 0}]
    result = client.post(url, json={'adopted': [artifact], 'lang': 'en'}).json()
    assert result['differences'] == '' and 'pick' in result['draft'] and 'drop' not in result['draft']
    payload = json.loads(sent[0]['input'])
    assert not payload['different_topics']
    assert any(row['topics'] == ['penetration', 'mass'] for row in payload['observations'])
    assert payload['adopted_tests'] == ['pick']


def test_recheck_publication_and_shared_budget(setup, monkeypatch):
    client, url, shared, artifact, sent = setup
    original = review_hints.urlopen

    def change(*args, **kwargs):
        shared['runs'][0]['artifacts'][0]['references'] = []
        return original(*args, **kwargs)

    monkeypatch.setattr(review_hints, 'urlopen', change)
    assert client.post(url, json={'adopted': [artifact]}).status_code == 409
    monkeypatch.setattr(review_hints, '_requests', review_hints.MAX_REQUESTS)
    assert client.post(url, json={'adopted': []}).json() == {'status': 'unavailable'}
    monkeypatch.setenv('SIMASSET_AI_HINTS', '0')
    assert client.post(url, json={'adopted': []}).json() == {'status': 'off'}
    assert len(sent) == 1
