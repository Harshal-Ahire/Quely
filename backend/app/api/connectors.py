import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from .. import config
from ..services import connectors, ingestion
from ..services.ratelimit import limiter
from .deps import client_ip, workspace
from .documents import create_documents

log = logging.getLogger("quely.connectors")
router = APIRouter(prefix="/connectors", tags=["connectors"])


class ConnectIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)
    token: str = Field(default="", max_length=600)
    email: str = Field(default="", max_length=200)


KINDS = {
    "github": lambda b: connectors.github(b.url, b.token),
    "notion": lambda b: connectors.notion(b.url, b.token),
    "confluence": lambda b: connectors.confluence(b.url, b.email, b.token),
    "gdrive": lambda b: connectors.google_drive(b.url),
}


@router.post("/{kind}", status_code=202)
def connect(kind: str, body: ConnectIn, request: Request, workspace_id: uuid.UUID = Depends(workspace)):
    """Fetch documents from a source and queue them. The token is used for this request only."""
    if kind not in KINDS:
        raise HTTPException(404, "Unknown source")
    limiter.check(client_ip(request), "connect", config.RATE_CONNECT_PER_HOUR, 3600, "connection attempts")
    try:
        fetched = KINDS[kind](body)
    except connectors.ConnectorError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception:
        log.exception("connector failed", extra={"kind": kind})  # never log the request body
        raise HTTPException(502, "That source returned something Quely could not read.") from None

    accepted, rejected = [], []
    for name, data in fetched:
        try:
            accepted.extend(ingestion.expand_upload(name, data))
        except ingestion.UploadError as exc:
            rejected.append(str(exc))
    if not accepted:
        raise HTTPException(400, "; ".join(rejected) or "No readable documents were found.")
    created, unchanged = create_documents(workspace_id, accepted[: config.MAX_FILES_PER_UPLOAD], origin=kind)
    return {"documents": created, "rejected": rejected, "unchanged": unchanged}
