from uuid import uuid4

from fastapi.testclient import TestClient
from simasset_review import api, meeting_position
from simasset_review.db import Settings


def test_presentation_cursor_lifetime_and_visibility(tmp_path, monkeypatch):
    client = TestClient(api.create_app(Settings(tmp_path, '')))
    url = '/api/meeting-position/' + str(uuid4())
    scene = dict(variant_id=str(uuid4()), round_id='test', run_id=str(uuid4()), seconds=0.5)
    owner = {'X-Reviewer-Session':'first'}
    guest = {'X-Reviewer-Session':'second'}
    shown = dict(outcomes={'pass':1}, runs=[scene])
    monkeypatch.setattr(api, 'read_shared_detail', lambda *_: shown)
    clock = [0]
    monkeypatch.setattr(meeting_position, 'monotonic', lambda: clock[0])
    assert client.post(url, headers=owner, json={**scene, 'memo':'private'}).status_code == 422
    assert client.post(url, headers=owner, json={**scene, 'run_id':str(uuid4())}).status_code == 404
    assert client.post(url, headers=owner, json=scene).status_code == 200
    assert client.post(url, headers=guest, json=scene).status_code == 409
    client.delete(url, headers=guest)
    assert client.get(url, headers=guest).json() == scene
    shown['outcomes'] = None
    assert client.get(url, headers=guest).status_code == 404
    shown['outcomes'] = {'pass':1}
    clock[0] += 16
    assert client.get(url, headers=guest).status_code == 404
    assert client.post(url, headers=owner, json=scene).status_code == 200
    client.delete(url, headers=owner)
    assert client.get(url, headers=guest).status_code == 404
