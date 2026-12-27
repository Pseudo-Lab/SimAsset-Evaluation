import csv
import json

import pytest

from simasset_review.engine_quality import (
    MASS_AGREES,
    MASS_DIFFERENT,
    RUN_PREFIX,
    USD_ONLY,
    analyze,
    planned_runs,
    raw_duplicates,
    read_asset,
    snapshot,
    unique_rows,
    verify_coverage,
)


def write_table(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def test_whole_inventory_separates_pairing_raw_files_and_proposal_crosswalk(tmp_path):
    assets = [
        ("palatial_d00048-bottle-a", "palatial_d00048-bottle-a", "2.4", "2.4000001"),
        ("palatial_n00588-bucket-b", "palatial_n00588-bucket-b_sim", "0.25", "2.97"),
        ("single-prop", "", "", ""),
    ]
    table = []
    indexes = []
    usd_objects = []
    result_objects = []
    coverages = []
    for name, counterpart, usd_mass, mj_mass in assets:
        asset_id = f"{name}_usd"
        usd_key = f"usd/assets/{asset_id}/asset.usd"
        table.append(dict(
            asset_id=asset_id, usd_path=usd_key, mujoco_result_asset=counterpart,
            usd_kg=usd_mass, mjcf_mass_kg=mj_mass, colliders="1" if counterpart else "",
            bodies="1" if counterpart else "", unresolved="0" if counterpart else "",
            unbound="0" if counterpart else "", matched_paths="50" if counterpart else "",
            references="", usd_sha256="", group="test", status="test",
            scope="질량 일치" if "d00048" in name else "질량 차이" if counterpart else "단독",
            audit="test", static_dynamic_restitution=json.dumps([[0, 0, 0]]) if counterpart else "",
        ))
        indexes.append(dict(
            asset_id=asset_id, usd_path=usd_key, mujoco_result_asset=counterpart,
            mjcf_asset_id=counterpart, mjcf_mass_kg=mj_mass, files="1", bytes="17",
            mujoco_json_mass_mjcf="mass_variant.xml" if counterpart.endswith("_sim") else "",
        ))
        usd_objects.append(f"17  {usd_key}")
        if counterpart:
            for path, test, condition, seed, artifacts in planned_runs(counterpart):
                coverages.append(dict(
                    asset_id=asset_id, mujoco_path=path, test=test, condition=condition, seed=seed, missing="",
                ))
                result_objects.extend(f"17  {path}/{name}" for name in artifacts)

    result_objects.append(f"17  {RUN_PREFIX}/drop/palatial_d00055-bowl-a/file_base_seed0/meta.json")
    result_objects.append(f"17  {RUN_PREFIX}/drop/palatial_d000550-unrelated/file_base_seed0/meta.json")
    write_table(tmp_path / "에셋_대응표.csv", table)
    write_table(tmp_path / "MuJoCo_경로점검.csv", coverages)
    write_table(tmp_path / "input/usd/index.csv", indexes)
    (tmp_path / "input/runs.txt").write_text("\n".join(result_objects))
    (tmp_path / "input/list.txt").write_text("\n".join(usd_objects))
    result = analyze(tmp_path)
    assert [item["comparison_scope"] for item in result["assets"]] == [MASS_AGREES, MASS_DIFFERENT, USD_ONLY]
    assert result["summary"]["snapshot_complete_paths"] == 100
    assert result["summary"]["local_complete_paths"] == 0
    assert result["assets"][-1]["verification"]["mujoco"]["coverage"] is None
    assert result["assets"][-1]["usd_kg"] is None
    assert result["assets"][0]["static_dynamic_restitution"] == [[0, 0, 0]]
    assert result["assets"][0]["verification"]["contact"]["cross_engine_equivalence"] == "unverified"
    proposals = {item["short_id"]: item for item in result["proposals"]}
    assert proposals["D00055"]["inventory_status"] == "outside_inventory"
    assert proposals["D00055"]["mujoco_result_ids"] == ["palatial_d00055-bowl-a"]
    assert proposals["N00588"]["variant_asset_ids"] == [
        "palatial_n00588-bucket-b_sim", "palatial_n00588-bucket-b_usd",
    ]


def test_missing_coverage_artifact_and_local_size_are_separate(tmp_path):
    asset = "fixture"
    rows = {}
    files = {}
    path = ""
    for path, test, condition, seed, artifacts in planned_runs(asset):
        rows[path] = dict(asset_id=asset, test=test, condition=condition, seed=str(seed), missing="")
        files.update({f"{path}/{name}": 5 for name in artifacts})
    del files[f"{path}/plot.png"]
    local = tmp_path / path / "meta.json"
    local.parent.mkdir(parents=True)
    local.write_text("{}")
    details, paths = verify_coverage(
        tmp_path, dict(asset_id=asset, mujoco_result_asset=asset, matched_paths=50), rows, files,
    )
    assert len(paths) == 50
    assert details["snapshot_complete_paths"] == 49
    assert details["local_any_paths"] == 1
    assert details["local_complete_paths"] == 0
    assert {item["code"] for item in details["issues"]} == {
        "raw_size_mismatch", "missing_snapshot_artifacts", "csv_snapshot_disagreement", "csv_count_mismatch",
    }


def test_zero_missing_duplicate_and_conflict_states(tmp_path):
    row = read_asset({"usd_kg": "0", "mjcf_mass_kg": "", "unbound": "0", "references": ""})
    assert row == {"usd_kg": 0.0, "mjcf_mass_kg": None, "unbound": 0, "references": None}
    with pytest.raises(ValueError, match="non-finite"):
        read_asset({"usd_kg": "NaN"})
    with pytest.raises(ValueError, match="duplicate"):
        unique_rows([{"key": "a"}, {"key": "a"}], "key")

    path = tmp_path / "listing.txt"
    path.write_text("4  a\n4  a\n0  b\n")
    assert snapshot(path) == ({"a": 4, "b": 0}, {"keys": 2, "duplicate_keys": ["a"], "zero_byte_keys": ["b"]})
    identical = dict(run_id="same", summary_sha256="a", meta_sha256="b")
    conflict = dict(run_id="conflict", summary_sha256="a", meta_sha256="b")
    assert raw_duplicates([identical, identical, conflict, {**conflict, "meta_sha256": "c"}]) == (
        ["same"], ["conflict"],
    )
