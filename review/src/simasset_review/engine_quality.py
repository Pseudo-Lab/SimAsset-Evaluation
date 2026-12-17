"""Recheck a staged USD/MuJoCo inventory without running either simulator."""
import argparse
import csv
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

RUN_PREFIX = "results/simasset-env-v4.4-20261210"
PLAN = {"settle": ("base",), "drop": ("base", "tilt30"), "incline": ("base", "yaw90")}
PROPOSALS = ("D00048", "D00055", "D00192", "N00588", "D00505", "N00996")
SHORT_ID = re.compile(r"(?i)^(?:palatial_)?([dn][0-9]{5})(?:[-_]|$)")
CSV_FLOATS = {"usd_kg", "mjcf_mass_kg"}
CSV_INTS = {"colliders", "bodies", "unresolved", "unbound", "matched_paths"}
MASS_REL_TOL = 1e-5
MASS_DIFFERENT = "paired_mass_different"
MASS_AGREES = "paired_mass_agree_friction_unconfirmed"
USD_ONLY = "usd_only"


def csv_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def finite_number(value):
    if value is None or value == "":
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"non-finite number: {value}")
    return number


def same_mass(left, right):
    return left is not None and right is not None and math.isclose(left, right, rel_tol=MASS_REL_TOL)


def short_id(value):
    match = SHORT_ID.match(value)
    return match[1].upper() if match else None


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def local_file(root, name):
    path = (root / name).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(root) or not path.is_file():
        return None
    return path


def snapshot(path):
    sizes = {}
    duplicates = []
    zero_byte = []
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            fields = line.strip().split(maxsplit=1)
            if len(fields) != 2 or not fields[0].isdecimal():
                continue
            size, key = int(fields[0]), fields[1]
            if key in sizes:
                duplicates.append(key)
            if not size:
                zero_byte.append(key)
            sizes[key] = size
    return sizes, {"keys": len(sizes), "duplicate_keys": duplicates, "zero_byte_keys": zero_byte}


def unique_rows(rows, key):
    result = {}
    for row in rows:
        value = row[key]
        if not value or value in result:
            raise ValueError(f"missing or duplicate {key}: {value!r}")
        result[value] = row
    return result


def read_asset(row):
    data = {}
    for field, value in row.items():
        if value is None or value == "":
            data[field] = None
        elif field in CSV_FLOATS:
            data[field] = finite_number(value)
        elif field in CSV_INTS:
            data[field] = int(value)
        elif field == "static_dynamic_restitution":
            tuples = json.loads(value)
            if any(len(item) != 3 or None in [finite_number(v) for v in item] for item in tuples):
                raise ValueError(f"invalid USD material triple: {value}")
            data[field] = tuples
        else:
            data[field] = value
    return data


def planned_runs(asset):
    for test, conditions in PLAN.items():
        for condition in conditions:
            for seed in range(10):
                path = f"{RUN_PREFIX}/{test}/{asset}/file_{condition}_seed{seed}"
                required = ["summary.csv", "meta.json", "timeseries.csv", f"timeseries_{test}.csv", "plot.png"]
                if seed == 0:
                    required.extend(["clip_visual.mp4", "clip_collision.mp4"])
                yield path, test, condition, seed, required


def verify_coverage(input_root, row, coverage, result_sizes):
    expected_paths = []
    issues = []
    local_complete = 0
    local_any = 0
    snapshot_complete = 0
    for path, test, condition, seed, required in planned_runs(row["mujoco_result_asset"]):
        expected_paths.append(path)
        listed = coverage.get(path)
        if listed is None:
            issues.append({"path": path, "code": "missing_csv_run"})
        elif (listed["asset_id"], listed["test"], listed["condition"], listed["seed"]) != (
            row["asset_id"], test, condition, str(seed)
        ):
            issues.append({"path": path, "code": "csv_identity_mismatch"})
        missing = []
        present_local = []
        for name in required:
            key = f"{path}/{name}"
            size = result_sizes.get(key)
            if size is None or size <= 0:
                missing.append(name)
            raw = local_file(input_root, key)
            if raw is not None:
                present_local.append(name)
                if size != raw.stat().st_size:
                    issues.append({"path": key, "code": "raw_size_mismatch"})
        if missing:
            issues.append({"path": path, "code": "missing_snapshot_artifacts", "files": missing})
        else:
            snapshot_complete += 1
        if listed is not None and set(listed["missing"].split()) != set(missing):
            issues.append({"path": path, "code": "csv_snapshot_disagreement"})
        if present_local:
            local_any += 1
        if len(present_local) == len(required):
            local_complete += 1
    if row["matched_paths"] != snapshot_complete:
        issues.append({"path": row["asset_id"], "code": "csv_count_mismatch"})
    return {
        "expected_paths": len(expected_paths),
        "snapshot_complete_paths": snapshot_complete,
        "local_any_paths": local_any,
        "local_complete_paths": local_complete,
        "issues": issues,
    }, expected_paths


def raw_runs(root, locations, input_root, inventory_result_ids):
    records = defaultdict(list)
    for location in locations:
        for summary in sorted(location.glob("*/*/file_*/summary.csv")):
            metrics = csv_rows(summary)
            if not metrics:
                raise ValueError(f"empty staged summary: {summary}")
            parent_asset = summary.parent.parent.name
            if parent_asset not in inventory_result_ids:
                continue
            raw = json.loads(summary.with_name("meta.json").read_text(encoding="utf-8"))
            first = metrics[0]
            path_test = summary.parent.parent.parent.name
            seed = int(first["seed"])
            expected_suffix = f"file_{first['condition']}_seed{seed}"
            identities = ("run_id", "asset_id", "asset_sha256", "test", "condition", "seed")
            if (
                any(any(row[key] != first[key] for key in identities) for row in metrics)
                or (parent_asset, path_test, summary.parent.name)
                != (first["asset_id"], first["test"], expected_suffix)
                or (raw["run_id"], raw["test"], raw["condition"], raw["seed"])
                != (first["run_id"], path_test, first["condition"], seed)
            ):
                raise ValueError(f"raw run identity mismatch: {summary}")
            parsed = {}
            for row in metrics:
                if row["metric"] in parsed:
                    raise ValueError(f"duplicate raw metric: {summary}")
                try:
                    value = finite_number(row["value"])
                    state = "empty" if value is None else "present"
                except ValueError:
                    value = None
                    state = "invalid"
                parsed[row["metric"]] = {
                    "value": value, "unit": row["unit"], "state": state,
                    "raw": row["value"] if state == "invalid" else None,
                }
            asset = raw["asset"]
            item = {
                "location": str(summary.parent.relative_to(root)),
                "source": "input_raw" if summary.is_relative_to(input_root) else "sensitivity_copy",
                "summary_sha256": digest(summary),
                "meta_sha256": digest(summary.with_name("meta.json")),
                "result_asset_id": first["asset_id"],
                "asset_sha256_reported": first["asset_sha256"],
                "scene_xml_sha256_reported": raw.get("scene_xml_sha256"),
                "run_id": first["run_id"],
                "seed": seed,
                "test": path_test,
                "condition": first["condition"],
                "status": first["status"],
                "mujoco": raw.get("mujoco"),
                "common_version": first.get("common_version"),
                "common_hash": first.get("common_hash"),
                "git_commit": raw.get("git_commit") or None,
                "timestep_s": raw.get("timestep"),
                "contact_rule": raw.get("contact_rule"),
                "mass_kg": asset.get("mass_kg"),
                "n_collision_geoms": asset.get("n_collision_geoms"),
                "asset_friction_slide_spin_roll": asset.get("friction"),
                "floor_friction_slide_spin_roll": (raw.get("floor") or {}).get("friction"),
                "friction_from": asset.get("friction_from"),
                "solref": asset.get("solref"),
                "solimp": asset.get("solimp"),
                "mjcf_path_reported": asset.get("path"),
                "metrics": parsed,
            }
            records[parent_asset].append(item)
    return records


def raw_duplicates(runs):
    hashes_by_id = defaultdict(set)
    counts = Counter()
    for run in runs:
        counts[run["run_id"]] += 1
        hashes_by_id[run["run_id"]].add((run["summary_sha256"], run["meta_sha256"]))
    return (
        sorted(key for key, count in counts.items() if count > 1 and len(hashes_by_id[key]) == 1),
        sorted(key for key, hashes in hashes_by_id.items() if len(hashes) > 1),
    )


def verify_package(input_root, row, index, sizes_by_prefix, inspect_usd):
    prefix = f"usd/assets/{row['asset_id']}"
    files = sizes_by_prefix.get(prefix, {})
    package = {
        "snapshot_files": len(files),
        "snapshot_bytes": sum(files.values()),
        "index_matches_snapshot": (
            row["usd_path"] in files
            and len(files) == int(index["files"])
            and sum(files.values()) == int(index["bytes"])
        ),
        "local_files": sum(local_file(input_root, key) is not None for key in files),
        "local_size_mismatches": [
            key for key, size in files.items()
            if (path := local_file(input_root, key)) is not None and path.stat().st_size != size
        ],
    }
    usd_path = local_file(input_root, row["usd_path"])
    provenance_path = local_file(input_root, f"{prefix}/provenance.json")
    if provenance_path:
        provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
        provenance["record_path"] = f"{prefix}/provenance.json"
        provenance["record_sha256"] = digest(provenance_path)
    else:
        provenance = None
    file_hash = digest(usd_path) if usd_path else None
    provenance_hash = provenance.get("usd_sha256") if provenance else None
    package["usd_file_sha256"] = file_hash
    package["usd_hash_matches_csv_and_provenance"] = (
        file_hash == row["usd_sha256"] == provenance_hash
        if file_hash and row["usd_sha256"] and provenance_hash else None
    )
    package["provenance_identity_matches"] = (
        (
            provenance.get("asset_id") == row["asset_id"]
            and provenance.get("mjcf_asset_id") == index["mjcf_asset_id"]
            and f"{prefix}/{provenance.get('usd')}" == row["usd_path"]
        ) if provenance else None
    )
    stage = inspect_usd(usd_path) if usd_path and inspect_usd else None
    package["stage_matches_inventory"] = (
        stage["bodies"] == row["bodies"]
        and stage["colliders"] == row["colliders"]
        and stage["unbound_colliders"] == row["unbound"]
        and len(stage["unresolved_dependencies"]) == row["unresolved"]
        and same_mass(stage["mass_kg"], row["usd_kg"])
        and [entry["values"] for entry in stage["material_triplets"]] == row["static_dynamic_restitution"]
        if stage and row["usd_kg"] is not None else None
    )
    return package, provenance, stage


def proposal_rows(assets, usd_sizes, result_sizes, prior_versions):
    rows = []
    for item_id in PROPOSALS:
        matches = [row for row in assets if row["short_id"] == item_id]
        result_ids = set()
        tests = set()
        for key in result_sizes:
            parts = key.split("/")
            if len(parts) >= 5 and "/".join(parts[:2]) == RUN_PREFIX and short_id(parts[3]) == item_id:
                result_ids.add(parts[3])
                tests.add(parts[2])
        listed_usd_ids = {
            key.split("/")[2] for key in usd_sizes
            if key.startswith("usd/assets/") and short_id(key.split("/")[2]) == item_id
        }
        asset_ids = sorted(item["asset_id"] for item in matches)
        variants = {
            variant for item in matches
            if (variant := item["verification"]["mujoco"]["json_mass_variant_path"])
        }
        variant_ids = sorted({item for item in result_ids if item.endswith("_sim")} | listed_usd_ids)
        prior = [
            {key: item.get(key) for key in ("namespace", "asset", "variant_id", "asset_hash")}
            for item in prior_versions
            if short_id(item.get("asset") or "") == item_id
        ]
        rows.append({
            "short_id": item_id,
            "asset_ids": asset_ids,
            "variant_asset_ids": variant_ids,
            "inventory_status": "in_inventory" if matches else "outside_inventory",
            "comparison_scopes": sorted({item["comparison_scope"] for item in matches}),
            "mujoco_result_ids": sorted(result_ids),
            "mujoco_snapshot_tests": sorted(tests),
            "json_mass_variant_paths": sorted(variants),
            "prior_version_records": prior,
        })
    return rows


def audit_staged_drop(root, input_raw):
    expected = root / "expected.json"
    batch_root = input_raw / "drop"
    if not expected.is_file() or not batch_root.is_dir():
        return None
    from .batch import audit
    result = audit(batch_root, expected)
    return {
        field: result.get(field)
        for field in (
            "expected_count", "checked_count", "valid_count", "invalid_count",
            "expected_coverage_verified", "ready_for_import", "issue_counts", "records",
        )
    }


def analyze(root, *, inspect_usd=None, prior_versions_path=None):
    root = root.resolve()
    input_root = root / "input"
    table_path = root / "에셋_대응표.csv"
    coverage_path = root / "MuJoCo_경로점검.csv"
    index_path = input_root / "usd/index.csv"
    usd_list_path = input_root / "list.txt"
    result_list_path = input_root / "runs.txt"
    table = unique_rows(csv_rows(table_path), "asset_id")
    index_rows = unique_rows(csv_rows(index_path), "asset_id")
    if table.keys() != index_rows.keys():
        raise ValueError("USD index and comparison asset IDs differ")
    unique_rows(list(table.values()), "usd_path")
    paired_rows = [row for row in table.values() if row["mujoco_result_asset"]]
    unique_rows(paired_rows, "mujoco_result_asset")
    coverage = unique_rows(csv_rows(coverage_path), "mujoco_path")
    usd_sizes, usd_list_stats = snapshot(usd_list_path)
    result_sizes, result_list_stats = snapshot(result_list_path)

    sizes_by_prefix = defaultdict(dict)
    for key, size in usd_sizes.items():
        parts = key.split("/")
        if parts[:2] == ["usd", "assets"] and len(parts) > 3:
            sizes_by_prefix["/".join(parts[:3])][key] = size
    input_raw = input_root / RUN_PREFIX
    sensitivity_raw = root / "sensitivity/mj" / RUN_PREFIX
    result_asset_ids = {row["mujoco_result_asset"] for row in paired_rows}
    evidence = raw_runs(root, (input_raw, sensitivity_raw), input_root, result_asset_ids)
    versions = csv_rows(prior_versions_path) if prior_versions_path else []
    versions_by_result = defaultdict(list)
    for record in versions:
        if record.get("namespace") == RUN_PREFIX.split("/")[-1]:
            versions_by_result[record["asset"]].append(record)

    assets = []
    expected_paths = set()
    summary = Counter({
        "assets": len(table), "paired": len(paired_rows),
        MASS_DIFFERENT: 0, MASS_AGREES: 0, USD_ONLY: 0,
    })
    for row in table.values():
        item = read_asset(row)
        index = index_rows[item["asset_id"]]
        result_asset = item["mujoco_result_asset"]
        flags = []
        if row["usd_path"] != index["usd_path"] or row["mujoco_result_asset"] != index["mujoco_result_asset"]:
            flags.append("index_mapping_mismatch")
        package, provenance, stage = verify_package(input_root, item, index, sizes_by_prefix, inspect_usd)
        if not package["index_matches_snapshot"]:
            flags.append("usd_snapshot_index_mismatch")
        if package["local_size_mismatches"]:
            flags.append("usd_local_size_mismatch")
        if package["local_files"] != package["snapshot_files"]:
            flags.append("usd_package_not_fully_local")
        for field, code in (
            ("usd_hash_matches_csv_and_provenance", "usd_hash_mismatch"),
            ("provenance_identity_matches", "usd_provenance_identity_mismatch"),
            ("stage_matches_inventory", "usd_structure_mismatch"),
        ):
            if package[field] is False:
                flags.append(code)
        if package["usd_file_sha256"]:
            summary["usd_files_hashed"] += 1
        if package["usd_hash_matches_csv_and_provenance"] is True:
            summary["usd_hashes_match_csv_and_provenance"] += 1
        if stage:
            summary["usd_stages_opened"] += 1
        if package["stage_matches_inventory"] is True:
            summary["usd_stages_match_inventory"] += 1
        if (item["bodies"] or 0) > 1:
            flags.append("usd_multiple_rigid_bodies")
        if item["unbound"]:
            flags.append("usd_unbound_physical_material")
        if item["unresolved"]:
            flags.append("usd_unresolved_dependency")
        if stage and stage["colliders_with_unauthored_material_values"]:
            flags.append("usd_material_values_not_authored")
        if stage and (stage["up_axis"], stage["meters_per_unit"], stage["kilograms_per_unit"]) != ("Z", 1.0, 1.0):
            flags.append("usd_units_or_axis_differ")
        codes = short_id(item["asset_id"])
        item["short_id"] = codes
        item["proposed_for_production"] = codes in PROPOSALS
        item["name"] = index.get("name") or None
        item["source"] = index.get("source") or None
        item["license"] = index.get("license") or None
        item["mass_basis"] = index.get("mass_basis") or None
        item["cause_candidates"] = index.get("cause_candidates") or None
        mujoco_rows = evidence.get(result_asset, [])
        prior_rows = versions_by_result[result_asset]
        duplicates, conflicts = raw_duplicates(mujoco_rows)
        version_hashes = sorted({entry["asset_hash"] for entry in prior_rows if entry.get("asset_hash")})
        raw_hashes = sorted({entry["asset_sha256_reported"] for entry in mujoco_rows})
        summary["raw_run_files_read"] += len(mujoco_rows)
        summary["raw_run_duplicate_copies"] += len(duplicates)
        summary["raw_run_conflicts"] += len(conflicts)
        if conflicts:
            flags.append("mujoco_raw_run_conflict")
        if len(version_hashes) > 1:
            flags.append("mujoco_multiple_prior_hashes")
        if raw_hashes and version_hashes and not set(raw_hashes).issubset(version_hashes):
            flags.append("mujoco_reported_hash_differs_from_prior")
        provenance_comparison = (provenance or {}).get("mjcf_compare") or {}
        usd_box = provenance_comparison.get("usd_box_mm")
        mujoco_box = provenance_comparison.get("mjcf_box_mm")
        dimensions_match = usd_box == mujoco_box if usd_box and mujoco_box else None
        if dimensions_match is False:
            flags.append("reported_bbox_dimensions_differ")
        if result_asset:
            if item["usd_kg"] is None or item["mjcf_mass_kg"] is None:
                raise ValueError(f"paired mass missing: {item['asset_id']}")
            scope = MASS_AGREES if same_mass(item["usd_kg"], item["mjcf_mass_kg"]) else MASS_DIFFERENT
            previous_scope = "질량 일치" if scope == MASS_AGREES else "질량 차이"
            if item["scope"] != previous_scope:
                flags.append("mass_class_disagrees_with_csv")
            if not same_mass(item["mjcf_mass_kg"], finite_number(index["mjcf_mass_kg"])):
                flags.append("index_mujoco_mass_mismatch")
            if provenance and not same_mass(item["mjcf_mass_kg"], provenance_comparison.get("mjcf_mass_kg_current")):
                flags.append("provenance_mujoco_mass_mismatch")
            if provenance and not same_mass(item["usd_kg"], (provenance.get("physics") or {}).get("mass_kg")):
                flags.append("provenance_usd_mass_mismatch")
            for run in mujoco_rows:
                raw_mass = run["metrics"].get("mass_kg", {})
                if (
                    raw_mass.get("unit") != "kg"
                    or not same_mass(raw_mass.get("value"), item["mjcf_mass_kg"])
                    or not same_mass(run["mass_kg"], item["mjcf_mass_kg"])
                ):
                    flags.append("raw_mujoco_mass_mismatch")
                if run["n_collision_geoms"] != item["colliders"]:
                    flags.append("raw_mujoco_and_usd_collider_count_differs")
            if not mujoco_rows:
                flags.append("mujoco_raw_not_staged")
            if scope == MASS_DIFFERENT:
                flags.append("mass_differs")
            flags.append("cross_engine_contact_unverified")
            coverage_details, paths = verify_coverage(input_root, item, coverage, result_sizes)
            expected_paths.update(paths)
            for key in ("expected_paths", "snapshot_complete_paths", "local_any_paths", "local_complete_paths"):
                summary[key] += coverage_details[key]
            if coverage_details["issues"]:
                flags.append("mujoco_coverage_issue")
        else:
            scope = USD_ONLY
            coverage_details = None
            flags.append("mujoco_pair_not_applicable")
        summary[scope] += 1
        item["comparison_scope"] = scope
        item["quality_flags"] = sorted(set(flags))
        variant = index.get("mujoco_json_mass_mjcf") or None
        item["verification"] = {
            "usd": {"package": package, "provenance": provenance, "stage": stage},
            "mujoco": {
                "coverage": coverage_details,
                "raw_runs": mujoco_rows,
                "raw_duplicate_run_ids": duplicates,
                "raw_conflicting_run_ids": conflicts,
                "prior_result_asset_hashes": version_hashes,
                "asset_xml_sha256_rehashed": None,
                "kind": index.get("mjcf_kind") or None,
                "json_mass_variant_path": variant,
            },
            "shape": {
                "usd_box_mm_provenance": usd_box,
                "mjcf_box_mm_provenance": mujoco_box,
                "provenance_box_dimensions_equal": dimensions_match,
                "usd_authored_collision_aabb_extent_mm": (
                    stage["authored_collision_aabb_extent_mm"] if stage else None
                ),
                "collision_geometry_equivalence": "unverified" if result_asset else "not_applicable",
            },
            "contact": {
                "cross_engine_equivalence": "unverified" if result_asset else "not_applicable",
                "matching_basis": None,
            },
        }
        assets.append(item)

    inputs = [table_path, coverage_path, index_path, usd_list_path, result_list_path]
    if (root / "expected.json").is_file():
        inputs.append(root / "expected.json")
    source_hashes = {str(path.relative_to(root)): digest(path) for path in inputs}
    if prior_versions_path:
        source_hashes[str(prior_versions_path)] = digest(prior_versions_path)
    return {
        "schema_version": 1,
        "summary": dict(summary),
        "assets": assets,
        "proposals": proposal_rows(assets, usd_sizes, result_sizes, versions),
        "diagnostics": {
            "usd_snapshot": usd_list_stats,
            "mujoco_snapshot": result_list_stats,
            "mujoco_coverage_csv_rows": len(coverage),
            "mujoco_coverage_unexpected_paths": sorted(coverage.keys() - expected_paths),
            "mujoco_staged_drop_bundle_audit": audit_staged_drop(root, input_raw),
            "input_file_sha256": source_hashes,
            "mass_relative_tolerance": MASS_REL_TOL,
            "package_archive_rehashed": False,
        },
    }


def csv_asset_row(item):
    flat = {key: value for key, value in item.items() if key != "verification"}
    verification = item["verification"]
    usd = verification["usd"]
    mujoco = verification["mujoco"]
    coverage = mujoco["coverage"] or {}
    stage = usd["stage"] or {}
    return {
        **flat,
        "usd_files_in_snapshot": usd["package"]["snapshot_files"],
        "usd_files_local": usd["package"]["local_files"],
        "usd_verified_file_sha256": usd["package"]["usd_file_sha256"],
        "usd_up_axis": stage.get("up_axis"),
        "usd_meters_per_unit": stage.get("meters_per_unit"),
        "usd_kilograms_per_unit": stage.get("kilograms_per_unit"),
        "usd_collision_approximations": stage.get("collision_approximations"),
        "usd_authored_collision_aabb_extent_mm": stage.get("authored_collision_aabb_extent_mm"),
        "mujoco_expected_paths": coverage.get("expected_paths"),
        "mujoco_snapshot_complete_paths": coverage.get("snapshot_complete_paths"),
        "mujoco_local_complete_paths": coverage.get("local_complete_paths"),
        "mujoco_json_mass_variant_path": mujoco["json_mass_variant_path"],
        "mujoco_prior_result_asset_hashes": mujoco["prior_result_asset_hashes"],
        "cross_engine_contact_equivalence": verification["contact"]["cross_engine_equivalence"],
    }


def write_csv(path, rows):
    fields = list(rows[0])
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(value, ensure_ascii=False) if isinstance(value, (list, dict)) else value
                for key, value in row.items()
            })


def main(argv=None):
    from .engine_quality_report import render_report
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Directory containing both CSV files and input/")
    parser.add_argument("--output", type=Path, required=True, help="Separate directory for the analysis outputs")
    parser.add_argument("--prior-versions", type=Path, help="Optional prior review export with variant and hash")
    parser.add_argument("--inspect-usd", action="store_true", help="Open staged USD with locally installed OpenUSD")
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if output.is_relative_to(args.source.resolve()):
        parser.error("--output must be outside the source directory")
    inspector = None
    if args.inspect_usd:
        from .engine_quality_usd import inspect_stage
        inspector = inspect_stage

    report = analyze(args.source, inspect_usd=inspector, prior_versions_path=args.prior_versions)
    output.mkdir(parents=True, exist_ok=True)
    filenames = (
        "assets.json",
        unicodedata.normalize("NFC", "에셋_품질점검.csv"),
        unicodedata.normalize("NFC", "데이터_품질점검.md"),
    )
    json_path, csv_path, notes_path = (output / name for name in filenames)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    write_csv(csv_path, [csv_asset_row(item) for item in report["assets"]])
    notes_path.write_text(render_report(report), encoding="utf-8")
    actual_names = {path.name for path in output.iterdir()}
    if any(name not in actual_names or not unicodedata.is_normalized("NFC", name) for name in filenames):
        raise ValueError("An output filename did not round-trip as NFC")
    print(json.dumps(report["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
