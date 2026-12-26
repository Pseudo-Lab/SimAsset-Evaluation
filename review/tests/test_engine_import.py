import copy
import json
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb
import pytest

from simasset_review import engine_import
from simasset_review.engine_import_source import Archive, difference, table


def test_csv_rejects_duplicate_id_and_nonfinite_value(tmp_path):
    path = tmp_path / "measurements.csv"
    fields = {"height": "mm"}
    path.write_text("group,seed,height\nnative,0,0\nnative,0,1\n")
    with pytest.raises(ValueError, match="duplicate group/seed"):
        table(Archive(tmp_path), path.name, fields)

    path.write_text("group,seed,height\nnative,0,nan\n")
    with pytest.raises(ValueError, match="non-finite"):
        table(Archive(tmp_path), path.name, fields)

    path.write_text("group,seed,height\nnative,0,0\nnative,1,\n")
    result = table(Archive(tmp_path), path.name, fields)
    assert result[("native", 0)][0]["height"] == 0
    assert result[("native", 1)][0]["height"] is None
    assert difference(0, None) is None


def test_additive_import_identity_and_deltas(database):
    def run(group, repeat, peak, seed=0):
        engine = "mujoco" if group == "mj" else "isaac_sim"
        key = f"{group}/seed{seed}/repeat{repeat}"
        return {
            "group": group, "seed": seed, "repeat": repeat, "run_key": key,
            "engine": engine, "engine_version": "test",
            "source_kind": "test", "source_run_id": key, "asset_sha256": "a" * 64,
            "metrics": {"peak_to_2s_mm": peak, "tilt_2s_deg": 0},
        }

    payload = {
        "dataset": {"dataset_id": "test"},
        "runs": [run("mj", 1, 0), run("native", 1, 7), run("native", 2, 8),
                 run("r0", 1, None), run("r0", 2, 9), run("r0", 1, 5, seed=1)],
        "repeat_pairs": [{"group": "native", "seed": 0, "same_side": 1}],
    }
    schema = Path(engine_import.__file__).with_suffix(".sql").read_text()
    with database.connect() as conn:
        before = conn.execute("SELECT count(*) AS count FROM review.v_test_coverage").fetchone()
        conn.execute(schema)
        conn.execute(schema)
        assert conn.execute("SELECT engine_comparison.ingest(%s, %s) AS status",
                            (Jsonb(payload), "a" * 64)).fetchone()["status"] == "imported"
        assert conn.execute("SELECT engine_comparison.ingest(%s, %s) AS status",
                            (Jsonb(payload), "a" * 64)).fetchone()["status"] == "duplicate"

        change = copy.deepcopy(payload)
        change["runs"][0]["metrics"]["peak_to_2s_mm"] = 1
        with pytest.raises(psycopg.errors.RaiseException, match="conflicting content"), conn.transaction():
            conn.execute("SELECT engine_comparison.ingest(%s, %s)", (Jsonb(change), "b" * 64))

        invalid = copy.deepcopy(payload)
        invalid["dataset"]["dataset_id"] = "missing-pair"
        invalid["repeat_pairs"] = [{"group": "r0", "seed": 1}]
        with pytest.raises(psycopg.errors.ForeignKeyViolation), conn.transaction():
            conn.execute("SELECT engine_comparison.ingest(%s, %s)", (Jsonb(invalid), "c" * 64))
        assert conn.execute("SELECT engine_comparison.export('missing-pair') AS data").fetchone()["data"] is None

        delta = conn.execute("SELECT comparison_scope, repeat, peak_delta_mm "
                             "FROM engine_comparison.descriptive_deltas "
                             "ORDER BY comparison_scope, repeat").fetchall()
        assert [row["peak_delta_mm"] for row in delta] == [None, 1, 7]
        assert [row["repeat"] for row in delta] == [1, 2, 1]
        after = conn.execute("SELECT count(*) AS count FROM review.v_test_coverage").fetchone()
        assert after == before

        exported = conn.execute("SELECT engine_comparison.export('test') AS data").fetchone()["data"]
        assert len(exported["runs"]) == 6
        assert exported["repeat_pairs"][0]["second_run_key"] == "native/seed0/repeat2"
        assert json.loads(engine_import.encoded_json(exported)) == exported
