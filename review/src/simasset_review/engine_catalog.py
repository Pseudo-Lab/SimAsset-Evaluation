"""Read-only local engine snapshots for the unified review server."""

import csv
import json
import math
import os
from pathlib import Path
import re
from uuid import UUID

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from .engine_view import VIEW, checked_file, manifest


COHORTS = {
    "same": ("시작일치_88쌍.csv", "same_start", 88),
    "adjusted": ("시작위치조정_43쌍.csv", "height_adjusted", 43),
}
METRICS = (
    "mass_kg", "end_s", "settle_time_s", "tilt_final_deg", "horizontal_disp_mm",
    "first_contact_s", "bounce_height_mm", "slide_mm", "runout_mm", "lateral_drift_mm",
    *(f"{axis}_{second}s_mm" for axis in "xyz" for second in (1, 2)),
)
NUMBERS = (
    "mass_delta_pct", "moved_mm", "want_gap_mm", "com_matched_gap_mm",
    "com_gap_1s_mm", "rotation_gap_1s_deg", "com_gap_2s_mm", "rotation_gap_2s_deg",
    *(f"{engine}_{metric}" for engine in ("mj", "isaac") for metric in METRICS),
)
TESTS = {("settle", "base"), ("drop", "base"), ("drop", "tilt30"), ("incline", "yaw90")}
BAD_EXPORT = (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError, csv.Error, RuntimeError)
HEADERS = {"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer"}


def _number(raw):
    if raw == "":
        return None
    value = float(raw)
    if not math.isfinite(value):
        raise ValueError("Non-finite metric")
    return value


def _cohort(root, filename, expected_group, count):
    rows, identities = [], set()
    with checked_file(root, filename).open(encoding="utf-8-sig", newline="") as stream:
        for record in csv.DictReader(stream):
            identity = record["asset"], record["test"], record["condition"]
            if (identity in identities or identity[1:] not in TESTS or record["seed"] != "0"
                    or record["start_group"] != expected_group
                    or not re.fullmatch(r"[A-Za-z0-9_.-]+", record["asset"])
                    or not re.fullmatch(r"[A-Z0-9]{6}", record["ID"])
                    or not record["asset"].startswith("palatial_" + record["ID"].lower() + "-")):
                raise ValueError("Invalid comparison identity")
            identities.add(identity)
            row = {key: record[key] for key in ("ID", "asset", "test", "condition")}
            for engine in ("mj", "isaac"):
                status = record[f"{engine}_status"]
                if status not in {"ok", "unsettled"}:
                    raise ValueError("Invalid status")
                row[f"{engine}_status"] = status
                row[f"{engine}_uuid"] = str(UUID(record[f"{engine}_uuid"]))
            for key in ("mj_asset_sha256", "usd_sha256"):
                if not re.fullmatch(r"[a-f0-9]{64}", record[key]):
                    raise ValueError("Invalid asset digest")
                row[key] = record[key]
            row.update({key: _number(record[key]) for key in NUMBERS})
            if row["moved_mm"] is None or (row["moved_mm"] == 0) != (expected_group == "same_start"):
                raise ValueError("Unexpected start adjustment")
            rows.append(row)
    if len(rows) != count:
        raise ValueError("Incomplete comparison")
    return rows


def _select(record, keys):
    return {key: record[key] for key in keys.split()}


def _snapshot(root):
    # Reuse the standalone viewer's inventory, run, CSV digest and media checks.
    entries = manifest(root)
    source = json.loads(entries["runs.json"].read_bytes())
    inventory = json.loads(entries["assets.json"].read_bytes())
    runs = []
    for run in source["runs"]:
        item = _select(run, "group seed repeat engine_version source_run_id asset_sha256 "
                       "contact_s peak_s peak_to_2s_mm tilt_2s_deg z_2s_mm xy_2s_mm initial_deg")
        item["evidence"] = [_select(file, "sha256") for file in run["evidence"]]
        settings = run["settings"]
        if run["group"] == "mj":
            item["settings"] = {"asset": _select(settings["asset"], "mass_kg friction n_collision_geoms")}
        else:
            item["settings"] = _select(settings, "measured_mass_kg material colliders")
        runs.append(item)
    # The full exports also contain filesystem paths, diagnostics and execution details.
    documents = {
        "runs.json": {
            "runs": runs,
            "repeat_pairs": [
                _select(p, "group seed original_deg second_deg peak_change_mm horizontal_change_mm")
                for p in source["repeat_pairs"]
            ],
        },
        "assets.json": {
            "summary": _select(inventory["summary"], "assets paired usd_only usd_stages_match_inventory "
                               "usd_hashes_match_csv_and_provenance"),
            "assets": [
                _select(a, "short_id name asset_id mujoco_result_asset mjcf_mass_kg usd_kg "
                        "colliders bodies static_dynamic_restitution unresolved unbound "
                        "matched_paths usd_sha256 comparison_scope quality_flags proposed_for_production")
                for a in inventory["assets"]
            ],
            "proposals": [_select(a, "inventory_status short_id") for a in inventory["proposals"]],
        },
    }
    media = {}
    for url, path in entries.items():
        if not url.startswith("media/"):
            continue
        if not url.endswith(".json"):
            media[url] = path
            continue
        raw = json.loads(path.read_bytes())
        doc = _select(raw, "group seed repeat points duration_s frame_source video csv csv_sha256")
        doc["frames"] = [{k: frame[k] for k in ("src", "t", "target_t", "focus") if k in frame}
                         for frame in raw["frames"]]
        if raw["video"]:
            doc["video_timing"] = _select(raw["video_timing"], "last_pts_s fps")
        documents[url] = doc
    return documents, media


def register_engine_routes(app: FastAPI, static_path: str):
    html = (VIEW / "workspace.html").read_text(encoding="utf-8").replace('"/static/', f'"{static_path}/')
    catalog = {"snapshot": "missing", "cohorts": {}}
    documents, media = {}, {}
    if directory := os.environ.get("SIMASSET_ENGINE_DIR"):
        try:
            documents, media = _snapshot(Path(directory).resolve(strict=True))
            catalog["snapshot"] = "ready"
        except BAD_EXPORT:
            catalog["snapshot"] = "invalid"
    comparison = os.environ.get("SIMASSET_COMPARISON_DIR")
    for key, spec in COHORTS.items():
        if not comparison:
            catalog["cohorts"][key] = "missing"
            continue
        try:
            rows = _cohort(Path(comparison).resolve(strict=True), *spec)
            documents[f"{key}.json"] = rows
            catalog["cohorts"][key] = "ready"
        except BAD_EXPORT:
            catalog["cohorts"][key] = "invalid"
    if all(value == "ready" for value in catalog["cohorts"].values()):
        # An asset can occur in both groups, a specific test/condition cannot.
        def keys(group):
            return {(r["asset"], r["test"], r["condition"]) for r in documents[group + ".json"]}

        if keys("same") & keys("adjusted"):
            for key in COHORTS:
                del documents[f"{key}.json"]
                catalog["cohorts"][key] = "invalid"
    documents["catalog.json"] = catalog
    # Enough to resolve aliases, cross-tab counts and deep links before loading measurements.
    routing = {
        "catalog": catalog,
        "assets": [_select(a, "short_id asset_id mujoco_result_asset")
                   for a in documents.get("assets.json", {}).get("assets", [])],
        "cohorts": {key: [_select(r, "ID asset") for r in documents[key + ".json"]]
                    for key, state in catalog["cohorts"].items() if state == "ready"},
    }
    encoded = json.dumps(routing, separators=(',', ':')).replace('<', r'\u003c')
    html = html.replace('<body>', '<body><script type="application/json" id="engine-index">'
                        + encoded + '</script>', 1)

    @app.api_route("/engines/", methods=["GET", "HEAD"], include_in_schema=False)
    def engines():
        return HTMLResponse(html, headers=HEADERS)

    @app.api_route("/engines/{name:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def evidence(name: str):
        if name in documents:
            return JSONResponse(documents[name], headers=HEADERS)
        path = media.get(name)
        if path is None or not path.is_file() or path.resolve() != path:
            raise HTTPException(404)
        return FileResponse(path, headers=HEADERS)
