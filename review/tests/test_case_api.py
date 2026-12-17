"""Real application, disposable PostgreSQL fixtures. No network requests."""
from uuid import uuid4

from test_team_decisions import payload, recorder_manifest, save, state

from simasset_review.case_embeddings import Embeddings, DIMENSIONS, prepare
from simasset_review.independent_reviews import close_round
from test_independent_reviews import case, open_round, submit
from test_shared_reviews import database, selected
from test_reviewer_session import client


def test_case_access_tracks_publication_and_files(database, client, selected, case):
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
    with database.connect() as conn:
        conn.execute("UPDATE asset_review_rounds SET publication_held=true WHERE round_id=%s",
                     (manifest["round_id"],))
    assert last != fingerprint()
    assert not listing(a)
    assert client.get(link, headers=a).status_code == 404
    with database.connect() as conn:
        conn.execute("UPDATE asset_review_rounds SET publication_held=false WHERE round_id=%s",
                     (manifest["round_id"],))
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
