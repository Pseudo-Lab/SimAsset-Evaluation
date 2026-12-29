"""Read-only failure case search, shared by the review application and offline preview."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .artifacts import ArtifactIntegrityError
from .case_constraints import ARM_EVENTS, ARMS, COUNTS
from .case_embeddings import Embeddings
from .case_ranking import search
from .case_source import Export, by_id

STATIC = Path(__file__).with_name("static")
BASE = "/api/case-search"
CHOICES = {
    "scope": {"history", "reason", "cited"},
    "subject": {"team", "personal"},
    "simulator": {"isaac"},
    "not_event": {"true"},
    "not_team": {"pass", "fail", "inconclusive", "pending"},
    **{key: ARM_EVENTS for key in ARMS},
}
FILTERS = {"test", "event", "team", "personal", "condition", "reviewer", "evidence",
           "channel", "threshold", "op"} | COUNTS | CHOICES.keys()


class SearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field("", max_length=400)
    filters: dict[str, str] = Field(default_factory=dict)
    semantic: bool = False
    compact: bool = False

    @field_validator("filters")
    @classmethod
    def known_filters(cls, filters):
        for key, value in filters.items():
            if key not in FILTERS or len(value) > 128:
                raise ValueError("Unknown search filter")
            if value and key in CHOICES and value not in CHOICES[key]:
                raise ValueError("Invalid filter option")
        return filters


def visibility_token(scope):
    # This is an invalidation marker only. Access is always checked on the request itself.
    if scope is None:
        return "offline"
    encoded = json.dumps(scope, default=str, sort_keys=True).encode()
    return hashlib.sha256(encoded).hexdigest()


def register(app, source, state, *, static_path="/static"):
    semantic = Embeddings(os.getenv("OPENAI_API_KEY") if os.getenv("SIMASSET_CASE_OPENAI") == "1" else None,
                          state / "vectors.sqlite3")

    @app.middleware("http")
    async def protect(request, call_next):
        if request.url.path.startswith((BASE, "/case-search", "/static/cases/", f"{static_path}/cases/")):
            if request.headers.get("sec-fetch-site") == "cross-site" and request.url.path.startswith(BASE):
                return JSONResponse({}, status_code=403)
            origin = request.headers.get("origin")
            if origin and origin not in ("http://" + request.headers["host"], "https://" + request.headers["host"]):
                return JSONResponse({}, status_code=403)
            response = await call_next(request)
            response.headers.update({"Cache-Control": "private, no-store", "Referrer-Policy": "no-referrer",
                                     "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin"})
            return response
        return await call_next(request)

    @app.get("/case-search", include_in_schema=False)
    def workspace():
        html = (STATIC/"cases/index.html").read_text(encoding="utf-8")
        html = html.replace('"/static/', f'"{static_path}/')
        return HTMLResponse(html.replace("<head>", f'<head><meta name="case-source" content="{source.mode}">', 1))

    @app.post(BASE)
    def query(data: SearchRequest, request: Request):
        check = source.scope(request) if source.mode == "database" else None
        initial = data.compact and not data.query.strip() and not data.filters
        if check is not None:
            rows = source.read(request, initial_scope=check, include_metrics=not initial)
        else:
            rows = source.read(request)
        lookup = by_id(rows)
        status = "disabled"

        def rank_prose(visible, query):
            nonlocal status
            scores = semantic.scores(visible, query)
            status = "active" if scores is not None else "key_rejected" if semantic.key_rejected else "unavailable"
            return scores

        rank = rank_prose if data.semantic and data.query.strip() else None
        payload = search(rows, data.query.strip(), data.filters, rank)
        # A session can expire or a round can reopen while the provider is responding.
        if check is not None and check != source.scope(request):
            raise HTTPException(403, "공개 상태가 달라졌습니다. 평가자를 다시 확인해주세요.")
        for item in payload["results"] + payload.get("related", []):
            row = lookup[item["id"]]
            item.update(asset=row["s"]["asset"], outcomes=row["s"]["outcomes"],
                        team_outcome=(row["team"] or {}).get("outcome", "pending"),
                        thumbnail_url=source.thumbnail(row, item))
            if initial:
                # Keep the values used for navigation and evidence matching. Empty filters carry no context.
                for key in tuple(item):
                    if key not in {"id", "asset", "team_outcome", "opinions", "thumbnail_url", "outcomes"} and not item[key]:
                        del item[key]
        roster = {o["reviewer_id"]: o["reviewer_name"] for row in rows for o in row["s"]["opinions"]}
        return {**payload, "visibility_token": visibility_token(check), "total_assets": len(rows), "semantic_status": status,
                "reviewers": [{"id": k, "name": v} for k, v in sorted(roster.items(), key=lambda x: x[1])]}

    @app.get(BASE + "/visibility")
    def visibility(request: Request):
        current = source.scope(request) if source.mode == "database" else None
        return {"visibility_token": visibility_token(current)}

    @app.get(BASE + "/{variant}")
    def detail(variant: UUID, request: Request):
        rows = source.read(request, str(variant))
        if not rows:
            raise HTTPException(404, "공개된 사례가 없습니다.")
        return rows[0]

    @app.get(BASE + "/{variant}/{kind}/{aid}")
    def evidence(variant: UUID, kind: str, aid: UUID, request: Request):
        if kind not in {"thumbnail", "artifacts"}:
            raise HTTPException(404)
        try:
            path = source.file(request, str(variant), str(aid), kind == "thumbnail")
        except ArtifactIntegrityError as exc:
            raise HTTPException(409, "원본 파일을 다시 확인해주세요.") from exc
        if not path or path.suffix not in {".mp4", ".webm", ".png", ".jpg", ".jpeg", ".csv"}:
            raise HTTPException(404)
        return FileResponse(path)


def preview(directory):
    """Only explicitly supplied, offline data. No reviewer DB, import, or mutation routes."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    register(app, Export(directory), Path(directory))
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])
    app.mount("/static", StaticFiles(directory=STATIC))

    @app.get("/")
    def home():
        return RedirectResponse("/case-search")
    return app


if __name__ == "__main__":
    import argparse
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("export", type=Path)
    parser.add_argument("--port", type=int, default=18768)
    args = parser.parse_args()
    uvicorn.run(preview(args.export), host="127.0.0.1", port=args.port, access_log=False)
