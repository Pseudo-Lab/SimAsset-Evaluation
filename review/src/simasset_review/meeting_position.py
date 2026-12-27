"""Short-lived, single-worker presentation cursor. No drafts, votes or media content."""
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .independent_reviews import ROUND_ID_PATTERN


class Position(BaseModel):
    model_config = ConfigDict(extra='forbid')
    variant_id: UUID
    round_id: str = Field(pattern=ROUND_ID_PATTERN)
    run_id: UUID
    seconds: float = Field(ge=0, le=86400, allow_inf_nan=False)


def register_positions(app, shared_review, selection):
    positions = {}
    lock = Lock()
    route = '/api/meeting-position/{room}'

    def check(position, request):
        shared = shared_review(position.variant_id, request, position.round_id)
        if not shared.get('outcomes') or not any(
            str(r['run_id']) == str(position.run_id) for r in shared.get('runs', [])
        ):
            raise HTTPException(404, 'Scene unavailable')

    def active(room):
        expired = monotonic() - 15
        for key in [key for key, row in positions.items() if row[0] < expired]:
            del positions[key]
        return positions.get(room)

    @app.post(route)
    def publish(room: UUID, position: Position, request: Request):
        check(position, request)
        owner = selection(request).digest
        with lock:
            current = active(room)
            if current and (current[1] != owner or current[2].round_id != position.round_id):
                raise HTTPException(409, 'Presentation already active')
            if not current and len(positions) >= 32:
                raise HTTPException(429, 'Too many presentations')
            positions[room] = monotonic(), owner, position
        return {'active': True}

    @app.get(route)
    def follow(room: UUID, request: Request):
        with lock:
            current = active(room)
        if not current:
            raise HTTPException(404, 'Presentation ended')
        check(current[2], request)
        return current[2]

    @app.delete(route)
    def stop(room: UUID, request: Request):
        with lock:
            current = active(room)
            if current and current[1] == selection(request).digest:
                del positions[room]
        return {'active': False}
