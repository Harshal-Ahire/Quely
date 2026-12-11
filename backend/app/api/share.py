import json
import secrets

from fastapi import APIRouter, HTTPException, Request
from psycopg.types.json import Jsonb

from .. import config, db
from ..services.ratelimit import limiter
from .deps import client_ip

router = APIRouter(prefix="/share", tags=["share"])


@router.post("", status_code=201)
async def create(request: Request):
    """Store a read-only snapshot of an answer or a map. Anyone with the link can view it."""
    limiter.check(client_ip(request), "share", config.RATE_SHARE_PER_HOUR, 3600, "shares")
    raw = await request.body()
    if len(raw) > config.MAX_SHARE_BYTES:
        raise HTTPException(413, "This snapshot is too large to share")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "Invalid snapshot") from None
    if not isinstance(payload, dict) or payload.get("kind") not in ("answer", "map"):
        raise HTTPException(400, "Invalid snapshot")
    share_id = secrets.token_urlsafe(9)
    with db.connection() as conn:
        conn.execute("INSERT INTO shares (id, payload) VALUES (%s, %s)", (share_id, Jsonb(payload)))
    return {"id": share_id, "expires_in_days": config.SHARE_TTL_DAYS}


@router.get("/{share_id}")
def read(share_id: str):
    with db.connection() as conn:
        row = conn.execute(
            "SELECT payload FROM shares WHERE id = %s AND created_at > now() - make_interval(days => %s)",
            (share_id, config.SHARE_TTL_DAYS),
        ).fetchone()
    if not row:
        raise HTTPException(404, "This link has expired or does not exist")
    return row["payload"]
