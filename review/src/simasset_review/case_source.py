"""Closed, published cases from the review database or an isolated offline export."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from uuid import UUID

from .artifacts import ArtifactIntegrityError, find_artifacts, verified_artifact_path
from .independent_reviews import (
    SHARED_ORDER, SHARED_PUBLIC, SHARED_TARGETS, has_decision_schema, has_publication_schema,
    read_shared_cases, shared_reviewer,
)


_LABELS = json.loads((Path(__file__).parent / "static/meeting/asset-names.json").read_text(encoding="utf-8"))


def korean_name(asset):
    short = asset.partition("_")[2].partition("-")[0]
    return _LABELS["names"].get(asset) or _LABELS["kr"].get(short, "")


def citations(row):
    for opinion in row["s"]["opinions"]:
        yield from opinion["evidence_points"]
    if row["team"]:
        yield from row["team"]["details"]["evidence"]


def cited_files(row):
    shared = row["s"]
    if row["team"]:
        decision = row["team"]["details"]
        if any(decision[k] != shared[k] for k in ("asset_hash", "round_id")):
            raise ArtifactIntegrityError("Wrong publication")
    pinned = {(r["run_id"], f["artifact_id"]): f for r in shared["runs"] for f in r["artifacts"]}
    for point in citations(row):
        if not (file := pinned.get((point["run_id"], point["artifact_id"]))):
            raise ArtifactIntegrityError("Unrelated evidence")
        yield point, file


def by_id(rows):
    return {r["id"]: r for r in rows}


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Export:
    """Explicit, single-user export. Never substituted for a reviewer session on the main app."""
    mode = "snapshot"

    def __init__(self, directory):
        self.directory = Path(directory).resolve(strict=True)
        self.media = self.directory / "media"
        read = lambda filename: json.loads((self.directory / filename).read_text(encoding="utf-8"))
        self.rows = read("round.json")["rows"]
        details, index = read("runs.json"), read("index.json")
        video = read("media/video_meta.json")
        self.files = {}
        self.thumbnails = {}
        self.lookup = by_id(self.rows)
        if len(self.rows) != len(self.lookup):
            raise ArtifactIntegrityError("Duplicate asset versions")
        for row in self.rows:
            s = row["s"]
            s["display_name_ko"] = korean_name(s["asset"])
            if (s["status"] not in {"mixed", "agreement", "hold", "different_reasons"}
                    or len(s["opinions"]) < 2 or not s["asset_hash"]):
                raise ArtifactIntegrityError("Not a published case")
            for run in s["runs"]:
                rid = run["run_id"]
                source, raw = index[rid], details[rid]
                if (raw["id"] != rid or source["variant_id"] != row["id"]
                        or source["asset_version"] != s["asset_hash"]
                        or source["execution_status"] != raw["status"]
                        or any(source[k] != run[k] for k in ("test_type", "condition", "seed", "common_hash"))):
                    raise ArtifactIntegrityError("Run fingerprint mismatch")
                run.update({k: raw[k] for k in ("metrics", "units", "status", "simulator_version")})
            for point, file in cited_files(row):
                aid, rid = point["artifact_id"], point["run_id"]
                stored_id, sha = details[rid]["files"][file["filename"]]
                suffix = Path(file["filename"]).suffix
                if (str(UUID(aid)) != stored_id or aid != stored_id or suffix not in {".mp4", ".png", ".csv"}
                        or point.get("sha256", sha) != sha):
                    raise ArtifactIntegrityError("Artifact fingerprint mismatch")
                self.files[row["id"], aid] = (self.media / (aid + suffix), sha)
                if suffix == ".mp4":
                    file.update(video[aid])
                    thumb = self.media / (aid + ".jpg")
                    if thumb.is_file():
                        self.thumbnails[row["id"], aid] = (thumb, digest(thumb))

    def read(self, request, variant=None):
        if variant is None:
            return self.rows
        return [self.lookup[variant]] if variant in self.lookup else []

    def thumbnail(self, row, hit):
        ids = set(hit.get("cited_artifact_ids", []))
        if not ids and not hit.get("citation_only"):
            ids = {p["artifact_id"] for p in citations(row)}
        matched = set(hit["run_ids"])
        for run in sorted(row["s"]["runs"], key=lambda r: r["run_id"] not in matched):
            if matched and run["run_id"] not in matched:
                continue
            for file in sorted(run["artifacts"], key=lambda f: f["filename"] != "clip_visual.mp4"):
                aid = file["artifact_id"]
                if aid in ids and (row["id"], aid) in self.thumbnails:
                    return f'/api/case-search/{row["id"]}/thumbnail/{aid}'
        return None

    def file(self, request, variant, aid, thumbnail):
        entry = (self.thumbnails if thumbnail else self.files).get((variant, aid))
        if entry:
            path, sha = entry
            if not path.is_file() or path.is_symlink() or digest(path) != sha:
                raise ArtifactIntegrityError("Missing or changed evidence")
            return path


class PublishedCases:
    """Only the reviewer's most recent assigned, closed round per asset."""
    mode = "database"

    def __init__(self, settings, selection):
        self.settings = settings
        self.selection = selection

    def scope(self, request, variant=None):
        with self.settings.connect() as conn:
            reviewer = shared_reviewer(conn, self.selection(request))
            if not has_publication_schema(conn):
                return reviewer, {}
            # A comparison is keyed by its round as well as its asset. Never silently
            # return an older publication when the most recent one is on hold.
            decision = ("(SELECT d.judgment_id FROM asset_review_decisions d "
                        "WHERE d.variant_id=t.variant_id AND d.round_id=t.round_id)"
                        if has_decision_schema(conn) else "NULL")
            query = ("SELECT " + decision + " AS decision,t.variant_id::text AS id,t.round_id,p.review_ids,r.publication_held,"
                     "r.closed_at,p.frozen_at,t.asset_hash,r.rubric_version " + SHARED_TARGETS)
            args = [reviewer]
            if variant:
                query += " AND t.variant_id=%s"
                args.append(UUID(variant))
            result = {}
            for item in conn.execute(query + SHARED_ORDER, args):
                result.setdefault(item["id"], item)
            return reviewer, {k: v for k, v in result.items() if v["closed_at"]
                              and not v["publication_held"] and len(v["review_ids"] or []) >= 2}

    def read(self, request, variant=None, *, initial_scope=None):
        # Reuse only the start-of-request check. Always authorize the
        # underlying query independently and check again after reading.
        viewer, permitted = initial_scope if initial_scope is not None else self.scope(request, variant)
        if not permitted:
            return []
        # Otherwise an older round for one variant can consume another variant's slot.
        scope = (" AND r.closed_at IS NOT NULL AND " + SHARED_PUBLIC +
                 " AND (t.variant_id,t.round_id) IN (SELECT * FROM unnest(%s::uuid[],%s::text[]))")
        rounds = [record["round_id"] for record in permitted.values()]
        ids = [UUID(v) for v in permitted]
        cases, _, _ = read_shared_cases(
            self.settings, self.selection(request), scope + SHARED_ORDER, (ids, rounds),
            limit=len(ids), cached=True, include_evidence=True)
        rows = []
        runs = {}
        for target, shared in cases:
            key = str(target["variant_id"])
            if (key not in permitted or target["round_id"] != permitted[key]["round_id"]
                    or not shared.get("opinions") or target["review_ids"] != permitted[key]["review_ids"]):
                continue
            shared.update({k: target[k] for k in ("round_id", "asset", "asset_hash", "rubric_version")})
            shared["display_name_ko"] = korean_name(shared["asset"])
            for r, fixed in zip(shared["runs"], target["runs"], strict=True):
                r.update(status=fixed["execution_status"], metrics={}, units={})
                runs[r["run_id"]] = r
            rows.append({"id": key, "s": shared, "team": None})
        with self.settings.connect() as conn:
            for m in conn.execute("""SELECT r.run_id::text AS rid,r.engine_version,d.metric_name,d.unit,
                      m.metric_value,m.metric_text,m.valid FROM test_runs r
                      LEFT JOIN run_metrics m USING(run_id) LEFT JOIN metric_definitions d USING(metric_id)
                      WHERE r.run_id=ANY(%s)""", ([UUID(k) for k in runs],)):
                run = runs[m["rid"]]
                run["simulator_version"] = m["engine_version"]
                if name := m["metric_name"]:
                    value = m["metric_value"] if m["metric_value"] is not None else m["metric_text"]
                    run["metrics"][name] = value if m["valid"] else None
                    run["units"][name] = m["unit"]
            if has_decision_schema(conn):
                lookup = by_id(rows)
                for d in conn.execute("""SELECT d.variant_id::text AS id,d.round_id,j.judgment_id,j.outcome,
                        j.reviewer,j.details FROM asset_review_decisions d
                        JOIN asset_judgments j USING(judgment_id) WHERE d.variant_id=ANY(%s)""", (ids,)):
                    row = lookup.get(d["id"])
                    if row and d["round_id"] == row["s"]["round_id"]:
                        row["team"] = {k: d[k] for k in ("judgment_id", "outcome", "reviewer", "details")}
        for row in rows:
            list(cited_files(row))
        if (viewer, permitted) != self.scope(request, variant):
            return []
        return rows

    def thumbnail(self, row, hit):
        return None

    def file(self, request, variant, aid, thumbnail):
        if thumbnail:
            return None
        start = self.scope(request, variant)
        rows = self.read(request, variant, initial_scope=start)
        if not rows or not any(p["artifact_id"] == aid for p in citations(rows[0])):
            return None
        with self.settings.connect() as conn:
            record = find_artifacts(conn, [UUID(aid)]).get(aid)
        if record:
            path = verified_artifact_path(self.settings.state/"objects", record)
            # A round can be put on hold while a large file is being hashed.
            if start == self.scope(request, variant):
                return path
