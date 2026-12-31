import csv
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from simasset_review import engine_catalog as catalog


def make_client():
    app = FastAPI()
    catalog.register_engine_routes(app, "/static/v-test")
    return TestClient(app)


def test_unconfigured_serves_shell_but_no_data(monkeypatch):
    monkeypatch.delenv("SIMASSET_ENGINE_DIR", raising=False)
    monkeypatch.delenv("SIMASSET_COMPARISON_DIR", raising=False)
    with make_client() as client:
        page = client.get("/engines/")
        assert 'data-workspace="engines"' in page.text
        assert '/static/v-test/navigation.js' in page.text
        assert client.get("/engines/catalog.json").json() == {
            "snapshot": "missing", "cohorts": {"same": "missing", "adjusted": "missing"},
        }
        for name in ["runs.json", "assets.json", "same.json", "adjusted.json", "db/runs.json"]:
            assert client.get("/engines/" + name).status_code == 404


def sample(**changes):
    return {**dict.fromkeys(catalog.NUMBERS, ""), "ID": "D00021", "asset": "palatial_d00021-demo",
            "test": "drop", "condition": "base", "seed": "0", "start_group": "same_start",
            "mj_status": "ok", "isaac_status": "unsettled", "moved_mm": "0",
            "mj_uuid": str(uuid4()), "isaac_uuid": str(uuid4()), "mj_asset_sha256": "a"*64,
            "usd_sha256": "b"*64, "mj_path": "unpublished", **changes}


def write_rows(path, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.parametrize("changes", [
    {"start_group": "height_adjusted"}, {"seed": "1"}, {"moved_mm": "1.5"},
    {"ID": "D00048"}, {"mj_end_s": "NaN"}, {"condition": "yaw90"},
])
def test_wrong_group_or_invalid_identity_rejected(tmp_path, changes):
    write_rows(tmp_path / "sample.csv", [sample(**changes)])
    with pytest.raises(ValueError):
        catalog._cohort(tmp_path, "sample.csv", "same_start", 1)


def test_only_valid_groups_with_distinct_pairs_are_served(tmp_path, monkeypatch):
    monkeypatch.setenv("SIMASSET_ENGINE_DIR", str(tmp_path / "unpublished"))
    monkeypatch.setenv("SIMASSET_COMPARISON_DIR", str(tmp_path))
    monkeypatch.setattr(catalog, "COHORTS", {
        "same": ("a.csv", "same_start", 1), "adjusted": ("b.csv", "height_adjusted", 1),
    })
    write_rows(tmp_path / "a.csv", [sample()])
    adjusted = sample(start_group="height_adjusted", moved_mm="1", condition="tilt30")
    write_rows(tmp_path / "b.csv", [adjusted])
    with make_client() as client:
        state = client.get("/engines/catalog.json")
        assert state.json()["snapshot"] == "invalid"
        assert "unpublished" not in state.text
        landing = client.get("/engines/").text
        assert 'id="engine-index"' in landing and 'D00021' in landing
        assert 'mj_path' not in landing and 'mj_uuid' not in landing and 'moved_mm' not in landing
        row, = client.get("/engines/same.json").json()
        assert row["com_gap_2s_mm"] is None and row["moved_mm"] == 0
        assert "mj_path" not in row
        assert client.get("/engines/adjusted.json").json()[0]["condition"] == "tilt30"
        assert client.get("/engines/a.csv").status_code == 404
        assert client.post("/engines/same.json").status_code == 405
    write_rows(tmp_path / "b.csv", [{**adjusted, "condition": "base"}])
    with make_client() as client:
        assert client.get("/engines/catalog.json").json()["cohorts"] == {
            "same": "invalid", "adjusted": "invalid",
        }
        assert client.get("/engines/same.json").status_code == 404
        assert client.get("/engines/adjusted.json").status_code == 404
