"""Validate the archived D00048 drop comparison and preserve its source identities."""

import csv
import hashlib
import io
import json
import math
import re
from pathlib import Path

DATASET = "palatial-d00048-drop-20261216"
ASSET = "palatial_d00048-bottle-container-591d14"
MJ_ROOT = Path("mj/results/simasset-env-v4.4-20261210/drop") / ASSET
BATCHES = {1: Path("verified/data-4peNadkL"), 2: Path("verified/order/data-ylgOnNVo")}
GROUPS = ("mj", "native", "r0", "f1", "f1r0")
SEEDS = tuple(range(10))
UNIT_FIELDS = {
    "initial_deg": "deg", "contact_s": "s", "contact_z_mm": "mm",
    "peak_to_2s_mm": "mm", "peak_s": "s", "rise_mm": "mm", "first_over45_s": "s",
    "tilt_2s_deg": "deg", "over45_2s": "flag", "z_2s_mm": "mm", "xy_2s_mm": "mm",
    "mj_end_s": "s", "tilt_mj_end_deg": "deg", "over45_mj_end": "flag",
    "z_mj_end_mm": "mm", "xy_mj_end_mm": "mm", "last_s": "s", "last_deg": "deg",
    "last_z_mm": "mm", "last_over45": "flag", "tilt_range_last100ms_deg": "deg",
    "z_range_last100ms_mm": "mm",
}
PAIR_FIELDS = {
    "original_deg": "deg", "second_deg": "deg", "same_side": "flag",
    "first_diff_step": "step", "peak_change_mm": "mm", "horizontal_change_mm": "mm",
}
RUN_ORDERS = {1: list(SEEDS), 2: [4, 3, 2, 1, 9, 8, 7, 6, 5, 0]}


def require(valid, source, reason):
    if not valid:
        raise ValueError(f"{source}: {reason}")


def close(left, right, tolerance=1e-7):
    return math.isclose(left, right, rel_tol=0, abs_tol=tolerance)


class Archive:
    def __init__(self, root):
        self.root = root
        self.files = {}

    def read(self, path):
        path = Path(path)
        data = (self.root / path).read_bytes()
        checksum = hashlib.sha256(data).hexdigest()
        entry = {"sha256": checksum, "bytes": len(data)}
        old = self.files.setdefault(path.as_posix(), entry)
        require(old == entry, path, "changed while importing")
        return data

    def json(self, path):
        return json.loads(self.read(path))

    def evidence(self, *paths):
        return [{"path": str(path), **self.files[str(path)]} for path in paths]


def number(value, kind):
    if value == "":
        return None
    if kind in ("seed", "step", "flag"):
        result = int(value)
        if result < 0 or (kind == "flag" and result > 1):
            raise ValueError(f"out-of-range {kind}: {value}")
        return result
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"non-finite value: {value}")
    return result


def table(archive, path, fields):
    reader = csv.DictReader(io.StringIO(archive.read(path).decode("utf-8-sig")))
    require(reader.fieldnames == ["group", "seed", *fields], path, "unexpected CSV columns")
    rows = {}
    for line, row in enumerate(reader, start=2):
        source = f"{path}:{line}"
        require(None not in row and None not in row.values(), source, "incorrect field count")
        require(bool(row["group"]) and bool(row["seed"]), source, "identity is missing")
        key = row["group"], number(row["seed"], "seed")
        require(key not in rows, source, f"duplicate group/seed {key}")
        rows[key] = ({name: number(row[name], kind) for name, kind in fields.items()}, line)
    return rows


def raw_samples(archive, path):
    rows = [
        {key: number(value, "number") for key, value in row.items()}
        for row in csv.DictReader(io.StringIO(archive.read(path).decode("utf-8-sig")))
    ]
    require(all(row["t"] is not None and close(row["t"], 0.002 * i, 1e-8)
                and row.get("step", i) == i for i, row in enumerate(rows)),
            path, "non-contiguous 2 ms samples")
    return rows


def tilt(row):
    qw, qx, qy, qz = (row[f"q{axis}"] for axis in "wxyz")
    norm = qw * qw + qx * qx + qy * qy + qz * qz
    require(close(norm, 1, 1e-5), "quaternion", "non-unit quaternion")
    return math.degrees(math.acos(max(-1, min(1, 1 - 2 * (qx * qx + qy * qy) / norm))))


def check_metrics(metrics, raw, first_contact, pose, path):
    angles = [tilt(row) for row in raw]
    final = raw[-1]
    at_2s = raw[1000]
    mj_end = pose["mj_step"]
    peak = max(range(first_contact, 1001), key=lambda i: raw[i]["z"])
    start = raw[0]
    require(all(close(start[f"q{axis}"], value, 1e-6)
                for axis, value in zip("wxyz", pose["quat_wxyz"], strict=True)),
            path, "initial orientation mismatch")
    require(all(close(start[axis], value, 0.1 if "on_floor" in start else 0.001)
                for axis, value in zip("xyz", pose["expected_com_mm"], strict=True)),
            path, "initial center of mass mismatch")
    def distance(row):
        return math.dist((start["x"], start["y"]), (row["x"], row["y"]))

    expected = {
        "initial_deg": angles[0], "contact_s": raw[first_contact]["t"],
        "contact_z_mm": raw[first_contact]["z"], "peak_to_2s_mm": raw[peak]["z"],
        "peak_s": raw[peak]["t"], "rise_mm": raw[peak]["z"] - raw[first_contact]["z"],
        "first_over45_s": next((row["t"] for row, angle in zip(raw, angles) if angle > 45), None),
        "tilt_2s_deg": angles[1000], "over45_2s": int(angles[1000] > 45),
        "z_2s_mm": at_2s["z"], "xy_2s_mm": distance(at_2s),
        "mj_end_s": raw[mj_end]["t"], "tilt_mj_end_deg": angles[mj_end],
        "over45_mj_end": int(angles[mj_end] > 45), "z_mj_end_mm": raw[mj_end]["z"],
        "xy_mj_end_mm": distance(raw[mj_end]), "last_s": final["t"], "last_deg": angles[-1],
        "last_z_mm": final["z"], "last_over45": int(angles[-1] > 45),
        "tilt_range_last100ms_deg": max(angles[-51:]) - min(angles[-51:]),
        "z_range_last100ms_mm": max(row["z"] for row in raw[-51:]) - min(row["z"] for row in raw[-51:]),
    }
    for name, value in expected.items():
        reported = metrics[name]
        # A blank optional source field is preserved. The threshold and the 2 s tilt
        # define the paired movement comparison and must be present.
        if reported is None and name not in ("tilt_2s_deg", "over45_2s"):
            require(value is None or name != "first_over45_s", path, f"missing observed {name}")
            continue
        require(value is not None and reported is not None and close(value, reported),
                path, f"source metric {name} does not match the raw time series")


def mj_evidence(archive, seed, cfg, manifest):
    directory = MJ_ROOT / f"file_base_seed{seed}"
    paths = [directory / name for name in manifest[str(seed)]]
    for path in paths:
        archive.read(path)
        require(archive.files[str(path)]["sha256"] == manifest[str(seed)][path.name],
                path, "MuJoCo archive hash mismatch")
    meta = archive.json(directory / "meta.json")
    report = csv.DictReader(io.StringIO(archive.read(directory / "summary.csv").decode("utf-8-sig")))
    identity = next(report)
    require(meta["run_id"] == identity["run_id"] and identity["asset_id"] == ASSET
            and identity["test"] == meta["test"] == "drop"
            and identity["condition"] == meta["condition"] == "base" and int(identity["seed"]) == seed
            and meta["seed"] == seed and close(meta["timestep"], cfg["dt_s"])
            and close(meta["gravity"][2], cfg["gravity_z"]) and close(meta["drop_height_m"], 1)
            and close(meta["asset"]["mass_kg"], cfg["mass_kg"])
            and meta["asset"]["n_collision_geoms"] == cfg["colliders"],
            directory, "MuJoCo run identity or configuration mismatch")
    sample_path = directory / "timeseries.csv"
    raw = raw_samples(archive, sample_path)
    contacts = raw_samples(archive, directory / "timeseries_drop.csv")
    require(len(raw) == len(contacts) == cfg["poses"][seed]["mj_step"] + 1,
            directory, "MuJoCo sample count mismatch")
    raw[0]["on_floor"] = contacts[0]["on_floor"]
    return raw, [row["on_floor"] > 0 for row in contacts], {
        "engine": "mujoco", "engine_version": meta["mujoco"], "original_source_repeat": None,
        "source_run_id": meta["run_id"], "source_kind": "team_shared_archive",
        "asset_sha256": identity["asset_sha256"], "evidence": archive.evidence(*paths),
        "settings": {key: meta[key] for key in ("common_version", "common_hash", "timestep", "integrator",
            "cone", "gravity", "drop_height_m", "contact_rule", "perturb", "floor", "scene_xml_sha256")}
        | {"asset": {key: meta["asset"][key] for key in
                    ("material", "mass_kg", "n_collision_geoms", "friction", "solref", "solimp")}},
    }


def batch_metadata(archive, repeat):
    batch = BATCHES[repeat]
    image = (archive.read(batch / "image.txt").decode()).strip()
    match = re.fullmatch(r"nvcr\.io/nvidia/isaac-sim:(\d+\.\d+\.\d+)@sha256:([0-9a-f]{64})", image)
    require(bool(match), batch, "missing pinned Isaac Sim image version")
    manifest_path = batch / "scripts.sha256"
    scripts = {}
    for line in archive.read(manifest_path).decode().splitlines():
        checksum, relative = line.split()
        require(relative in ("matrix.py", "run.sh", "input/settings.json"), batch, "invalid script path")
        path = Path(relative) if relative.startswith("input/") else batch.parent / relative
        if relative == "input/settings.json":
            path = Path("settings.json")
        archive.read(path)
        require(archive.files[str(path)]["sha256"] == checksum, path, "script/settings hash mismatch")
        scripts[relative] = checksum
    require(scripts.keys() == {"matrix.py", "run.sh", "input/settings.json"}, batch, "incomplete script manifest")
    return {"image": image, "engine_version": match.group(1), "scripts": scripts,
            "execution_order": RUN_ORDERS[repeat], "batch_id": batch.name}


def isaac_evidence(archive, group, seed, repeat, cfg, batch):
    directory = BATCHES[repeat] / group / f"seed{seed}"
    diag_path = directory / "diagnostic.json"
    sample_path = directory / "isaac.csv"
    diag = archive.json(diag_path)
    raw = raw_samples(archive, sample_path)
    require(diag["group"] == group and diag["seed"] == seed and diag["material"] == cfg["groups"][group]
            and diag["floor_static_dynamic_restitution"] == [1, 1, 0]
            and len(raw) == diag["samples"] == cfg["steps"] + 1
            and diag["colliders"] == cfg["colliders"] and close(diag["dt"], cfg["dt_s"])
            and close(diag["measured_mass_kg"], cfg["mass_kg"], 1e-5)
            and all(close(left, right) for left, right in zip(diag["measured_com_m"], cfg["com_local_m"], strict=True)),
            directory, "Isaac run diagnostic differs from the recorded configuration")
    return raw, [row["contact_N"] > 0.0001 for row in raw], {
        "engine": "isaac_sim", "engine_version": batch["engine_version"],
        "original_source_repeat": None,
        "source_run_id": f'{batch["batch_id"]}/{group}/seed{seed}',
        "source_kind": "local_experiment_archive",
        "asset_sha256": cfg["files"][cfg["usd_name"]], "evidence": archive.evidence(diag_path, sample_path),
        "settings": diag | {"image": batch["image"], "scripts": batch["scripts"],
                            "execution_order": batch["execution_order"]},
    }


def run_key(group, seed, repeat):
    return f"{group}/seed{seed}/repeat{repeat}"


def difference(before, after):
    return None if before is None or after is None else after - before


def build(archive):
    cfg = archive.json("settings.json")
    require(cfg["asset"] == ASSET and cfg["test"] == "drop" and cfg["condition"] == "base"
            and cfg["groups"].keys() == set(GROUPS[1:]) and close(cfg["dt_s"], 0.002)
            and cfg["steps"] == 2000 and [pose["seed"] for pose in cfg["poses"]] == list(SEEDS),
            "settings.json", "unexpected dataset identity, group, sample or seed configuration")
    archive.json("expected.json")
    manifest = archive.json("mj_hashes.json")
    paired = table(archive, "paired.csv", UNIT_FIELDS)
    alternate = table(archive, "alternate.csv", UNIT_FIELDS)
    sequence = table(archive, "sequence.csv", PAIR_FIELDS)
    original_keys = {(group, seed) for group in GROUPS for seed in SEEDS}
    repeat_keys = {(group, seed) for group in GROUPS[1:] for seed in SEEDS}
    auxiliary = {(f"{group}_repeat{repeat}", 0) for group in GROUPS[1:] for repeat in (1, 2)}
    require(paired.keys() == original_keys, "paired.csv", "original run coverage mismatch")
    require(sequence.keys() == repeat_keys, "sequence.csv", "repeat pair coverage mismatch")
    require(alternate.keys() == repeat_keys | auxiliary, "alternate.csv", "second pass coverage mismatch")
    batches = {repeat: batch_metadata(archive, repeat) for repeat in BATCHES}
    require(batches[1]["image"] == batches[2]["image"], "image.txt", "Isaac image drift across passes")

    runs = []
    pairs = []
    raw_originals = {}
    for repeat, source, rows in ((1, "paired.csv", paired), (2, "alternate.csv", alternate)):
        for group, seed in sorted(original_keys if repeat == 1 else repeat_keys):
            pose = cfg["poses"][seed]
            raw, contacts, evidence = (mj_evidence(archive, seed, cfg, manifest) if group == "mj"
                                       else isaac_evidence(archive, group, seed, repeat, cfg, batches[repeat]))
            require(len(raw) > pose["mj_step"] >= 1000 and any(contacts), source, "missing comparison horizon or contact")
            metrics, line = rows[group, seed]
            check_metrics(metrics, raw, contacts.index(True), pose, f"{source}:{line}")
            runs.append({
                "group": group, "seed": seed, "repeat": repeat, "run_key": run_key(group, seed, repeat),
                "pass_kind": "baseline_order" if repeat == 1 else "changed_order",
                "material_kind": "native" if group in ("mj", "native") else "modified",
                "source_table": source, "source_line": line, "pose": pose, "metrics": metrics,
                **evidence,
            })
            if repeat == 1:
                raw_originals[group, seed] = raw
                continue
            original = paired[group, seed][0]
            pair, pair_line = sequence[group, seed]
            delta = next((i for i, (a, b) in enumerate(zip(raw_originals[group, seed], raw, strict=True))
                          if a != b), None)
            expected_pair = {
                "original_deg": original["tilt_2s_deg"], "second_deg": metrics["tilt_2s_deg"],
                "same_side": int(original["over45_2s"] == metrics["over45_2s"]), "first_diff_step": delta,
                "peak_change_mm": difference(original["peak_to_2s_mm"], metrics["peak_to_2s_mm"]),
                "horizontal_change_mm": difference(original["xy_2s_mm"], metrics["xy_2s_mm"]),
            }
            require(all(value == pair[key] or (value is not None and pair[key] is not None and close(value, pair[key]))
                        for key, value in expected_pair.items()),
                    f"sequence.csv:{pair_line}", "repeat pair evidence mismatch")
            pairs.append(pair | {"group": group, "seed": seed, "source_table": "sequence.csv",
                                 "source_line": pair_line, "original_run_key": run_key(group, seed, 1),
                                 "second_run_key": run_key(group, seed, 2)})
    return {
        "dataset": {"dataset_id": DATASET, "asset_code": "D00048", "asset_name": ASSET,
                    "protocol": "D00048 drop comparison, fixed native units, 2 s observation",
                    "origin": "archived_measurements", "metric_units": UNIT_FIELDS,
                    "observation": {"time_s": 2, "tilt_threshold_deg": 45, "threshold_rule": "strictly_greater"},
                    "repeat_pair_units": PAIR_FIELDS,
                    "settings": {key: val for key, val in cfg.items() if key != "poses"},
                    "provenance": {"source_files": archive.files, "isaac_batches": batches,
                                   "repeat_index_convention": "1 and 2 index comparison passes, not source repeats",
                                   "missing": ["MuJoCo repeat measurements", "verified common origin content hash"],
                                   "excluded": ["alternate.csv auxiliary seed-0 reruns", "additional photography pass"],
                                   "comparability": "Descriptive differences at fixed time on linked asset identifiers; material laws differ."}},
        "runs": runs, "repeat_pairs": pairs,
    }
