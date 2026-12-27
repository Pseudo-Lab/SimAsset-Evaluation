"""Serve a read-only D00048 comparison from local DB and inventory exports."""

import argparse
import hashlib
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
import uvicorn


STATIC = Path(__file__).with_name("static")
VIEW = STATIC / "engines"


def checked_file(root, relative):
    path = (root / relative).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Invalid local evidence path: {relative}")
    return path


def manifest(directory):
    """Only publish files declared in the two exports and matched by run key."""
    root = directory.resolve(strict=True)
    runs = checked_file(root, "db/runs.json")
    assets = checked_file(root, "quality/assets.json")
    dataset = json.loads(runs.read_bytes())
    inventory = json.loads(assets.read_bytes())
    entries = {
        "": VIEW / "index.html",
        "mark.svg": STATIC / "mark.svg",
        "runs.json": runs,
        "assets.json": assets,
        **{f.name: f for f in VIEW.iterdir() if f.suffix in {".mjs", ".css"}},
    }
    if dataset["dataset"]["asset_code"] != "D00048":
        raise ValueError("Expected D00048")
    if len(inventory["assets"]) != inventory["summary"]["assets"]:
        raise ValueError("Incomplete inventory")
    bottle, = [a for a in inventory["assets"] if a["short_id"] == "D00048"]
    expected = {(g, s, r) for g in ("mj", "native", "r0", "f1", "f1r0")
                for s in range(10) for r in ((1,) if g == "mj" else (1, 2))}
    for run in dataset["runs"]:
        identity = run["group"], run["seed"], run["repeat"]
        if identity not in expected:
            raise ValueError(f"Duplicate or unknown run: {identity}")
        expected.remove(identity)
        if identity[0] != "mj" and run["asset_sha256"] != bottle["usd_sha256"]:
            raise ValueError("Unexpected USD hash")
        stem = "media/" + "-".join(map(str, identity))
        source = checked_file(root / "public", stem + ".json")
        entries[stem + ".json"] = source
        media = json.loads(source.read_bytes())
        if identity != (media["group"], media["seed"], media["repeat"]):
            raise ValueError(f"Incorrect media: {identity}")
        for url in [media["csv"], media["video"], *(frame["src"] for frame in media["frames"])]:
            if url is None:
                continue
            if url not in {stem + ".csv", stem + ".mp4"} and not (
                url.startswith(stem + "-") and url.endswith(".png") and url[len(stem)+1:-4].isdigit()
            ):
                raise ValueError("Media filename mismatch")
            entries[url] = checked_file(root / "public", url)
        digest = hashlib.sha256(entries[media["csv"]].read_bytes()).hexdigest()
        if digest != media["csv_sha256"] or not any(e["sha256"] == digest for e in run["evidence"]):
            raise ValueError(f"CSV does not match DB: {identity}")
    if expected or len(dataset["repeat_pairs"]) != 40:
        raise ValueError("Missing comparison data")
    return entries


def app_for(files):
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)

    @app.api_route("/{filename:path}", methods=["GET", "HEAD"])
    def read(request: Request, filename: str):
        path = files.get(filename)
        if path is None:
            raise HTTPException(404)
        return FileResponse(path, headers={"Cache-Control": "no-cache", "Referrer-Policy": "no-referrer"})

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="Contains db/, quality/ and public/media/")
    parser.add_argument("--port", type=int, default=18717)
    args = parser.parse_args()
    uvicorn.run(app_for(manifest(args.directory)), host="127.0.0.1", port=args.port, access_log=False)
