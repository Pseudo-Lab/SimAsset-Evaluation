"""Real application, disposable PostgreSQL fixtures. No network requests."""
import pytest
from uuid import uuid4

from test_team_decisions import payload, recorder_manifest, save, state

from simasset_review.case_embeddings import Embeddings, DIMENSIONS, prepare
from simasset_review.independent_reviews import close_round
from test_independent_reviews import case, open_round, submit
from test_shared_reviews import database, selected
from test_reviewer_session import client


def test_case_access_tracks_publication_and_files(database, client, selected, case, monkeypatch):
    variant, path, run, manifest = case
    manifest = recorder_manifest(manifest)
    a, b, outsider = selected
    root = "/api/case-search"
    detail = root + "/" + run["variant_id"]
    ref = next(f["artifact_id"] for f in run["artifacts"] if f["filename"] == "timeseries.csv")
    link = detail + "/artifacts/" + ref

    def listing(headers):
        response = client.post(root, json={}, headers=headers)
        assert "no-store" in response.headers["cache-control"]
        return response.json()["results"]

    assert client.post(root, json={}).status_code == 403
    assert client.post(root, json={}, headers={"origin": "https://example.org"}).status_code == 403
    assert client.get("/case-search").status_code == 200
    assert client.post(root, json={"filters":{"bogus":"yes"}}, headers=a).status_code == 422
    open_round(database, manifest)
    submit(client, path, a, manifest, evidence_ids=[ref],
           evidence_points=[{"artifact_id":ref,"seconds":0}], memo="review by A")
    submit(client, path, b, manifest, memo="review by B")
    assert not listing(a)
    assert client.get(detail, headers=b).status_code == 404
    close_round(database, manifest["round_id"])
    assert not listing(outsider)
    assert not client.post(root, headers=outsider, json={'compact': True}).json()['results']
    compact = client.post(root, headers=b, json={'compact': True}).json()['results']
    assert [record['id'] for record in compact] == [run['variant_id']]
    assert all('metrics' not in record for record in compact)
    assert client.get(link, headers=outsider).status_code == 404
    assert [hit["id"] for hit in listing(b)] == [run["variant_id"]]
    assert client.get(link, headers=b).status_code == 200
    assert client.get(detail + "/artifacts/" + str(uuid4()), headers=b).status_code == 404
    shared = client.get(detail, headers=b).json()["s"]
    assert {o["memo"] for o in shared["opinions"]} == {"review by A", "review by B"}
    assert shared["runs"][0]["metrics"]["motion_mode"] == "sliding"
    assert shared["runs"][0]["units"]["peak_pen"] == "m"
    def fingerprint():
        return client.get(root + "/visibility", headers=a).json()["visibility_token"]
    first = fingerprint()
    assert client.post(root, headers=a, json={}).json()["visibility_token"] == first
    ready = state(client, variant, manifest, a)
    save(client, variant, a, payload(manifest, ready, evidence_ids=[ref]))
    assert first != fingerprint()
    last = fingerprint()
    assert listing(a)[0]["team_outcome"] == "pass"
    assert client.get(detail, headers=a).json()["team"]["details"]["evidence"][0]["artifact_id"] == ref
    # Simulate an operator holding the publication while a video is verified.
    from simasset_review import case_source
    verify = case_source.verified_artifact_path

    def hold_after_hash(*args):
        path = verify(*args)
        with database.connect() as conn:
            conn.execute("UPDATE asset_review_rounds SET publication_held=true WHERE round_id=%s",
                         (manifest["round_id"],))
        return path

    with monkeypatch.context() as patch:
        patch.setattr(case_source, "verified_artifact_path", hold_after_hash)
        assert client.get(link, headers=a).status_code == 404
    assert last != fingerprint()
    assert not listing(a)
    assert client.get(link, headers=a).status_code == 404
    with database.connect() as conn:
        conn.execute("UPDATE asset_review_rounds SET publication_held=false WHERE round_id=%s",
                     (manifest["round_id"],))
    assert listing(b)[0]["id"] == run["variant_id"]
    assert client.get(link, headers=a).status_code == 200
    open_round(database, {**manifest,"round_id":manifest["round_id"]+"-2"})
    assert not listing(a)
    assert client.get(detail, headers=b).status_code == 404
    assert client.get(link, headers=b).status_code == 404


def test_passages_cached_queries_ephemeral(tmp_path, monkeypatch):
    row = {"id":"test","team":None,"s":{"opinions":[
        {"reviewer_id":"one","reviewer_name":"Alice","memo":"Alice saw slipping https://example.org"},
        {"reviewer_id":"other","reviewer_name":"Bob","memo":None}]}}
    assert prepare("Bob bob@example.com", ["Bob"]) == ""
    received = []
    def embed(texts):
        received.extend(texts)
        return [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts]
    cache = tmp_path/"cache.sqlite"
    client = Embeddings("placeholder", cache)
    monkeypatch.setattr(client, "request", embed)
    assert client.scores([row], "sliding") == {("test","one"):1}
    assert client.scores([row], "sliding") == {("test","one"):1}
    assert received == ["saw slipping","sliding"]
    client = Embeddings("placeholder", cache)
    monkeypatch.setattr(client, "request", embed)
    assert client.scores([row], "sliding")
    assert received == ["saw slipping","sliding","sliding"]
    assert b"slipping" not in cache.read_bytes() and b"sliding" not in cache.read_bytes()
    def unavailable(texts):
        raise TimeoutError
    monkeypatch.setattr(client, "request", unavailable)
    assert client.scores([row], "new question") is None
    assert Embeddings(None, cache).scores([row], "sliding") is None


def test_snapshot_rejects_replaced_evidence_and_wrong_asset(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from simasset_review.case_api import register
    from simasset_review.case_source import Export, digest

    variant, aid = str(uuid4()), str(uuid4())
    clip = tmp_path / "example.mp4"
    clip.write_bytes(b"example")
    # Minimal offline index; replace only the disposable copy between requests.
    source = Export.__new__(Export)
    source.files = {(variant, aid): (clip, digest(clip))}
    app = FastAPI()
    register(app, source, tmp_path)
    url = f"/api/case-search/{variant}/artifacts/{aid}"
    with TestClient(app) as http:
        assert http.get(url).content == b"example"
        assert http.get(url.replace(variant, str(uuid4()))).status_code == 404
        clip.write_bytes(b"changed")
        assert http.get(url).status_code == 409
        clip.unlink()
        assert http.get(url).status_code == 409


def test_semantic_failure_keeps_keyword_results(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from simasset_review.case_api import register

    class Source:
        mode = "snapshot"

        def read(self, request):
            return [{"id": "cup", "team": None, "s": {
                "asset": "libero_white_bowl_sim", "runs": [], "outcomes": {"pass": 1},
                "opinions": [{"reviewer_id": "a", "reviewer_name": "Reviewer",
                              "memo": "Slipping", "outcome": "pass", "evidence_points": []}]
            }}]

        def thumbnail(self, row, item):
            return None

    calls = []

    def outage(self, texts):
        calls.append(1)
        raise TimeoutError

    monkeypatch.setattr(Embeddings, "request", outage)
    monkeypatch.setenv("SIMASSET_CASE_OPENAI", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    app = FastAPI()
    register(app, Source(), tmp_path)
    with TestClient(app) as http:
        def search_cases(semantic):
            return http.post("/api/case-search", json={"query": "slipping", "semantic": semantic}).json()
        base = search_cases(False)
        assert base["results"] and not calls
        for query in ("팀 불통과", "D00048", "두 그리퍼 모두 F4", "팀 통과 또는 팀 보류", "실패"):
            local = http.post("/api/case-search", json={"query": query, "semantic": True}).json()
            assert local["semantic_status"] == "disabled" and not calls
        for _ in range(2):
            response = search_cases(True)
            assert response["semantic_status"] == "unavailable"
            assert response["results"] == base["results"]
        assert len(calls) == 1


@pytest.mark.parametrize("code,rejected", [(401, True), (403, True), (429, False)])
def test_an_expired_key_falls_back_to_keywords_with_a_reason(tmp_path, monkeypatch, code, rejected):
    class Connection:
        def __init__(self, *_, **__): pass
        def request(self, *_): pass
        def getresponse(self): return type("Response", (), {"status": code})
        def close(self): pass
    monkeypatch.setattr("simasset_review.case_embeddings.http.client.HTTPSConnection", Connection)
    client = Embeddings("expired", tmp_path/"cache.sqlite")
    row = {"id":"test","team":None,"s":{"opinions":[{"reviewer_id":"one","reviewer_name":"Alice","memo":"slipping"}]}}
    assert client.scores([row], "sliding") is None and client.key_rejected is rejected
    assert client.scores([row], "sliding") is None and client.key_rejected is rejected   # still paused
    # A new key works again without leaving the warning behind.
    client.retry_at = 0
    monkeypatch.setattr(client, "request", lambda texts: [[1.0] + [0.0] * (DIMENSIONS - 1) for _ in texts])
    assert client.scores([row], "sliding") and client.key_rejected is False
