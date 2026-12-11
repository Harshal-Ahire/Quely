import uuid

from fastapi import APIRouter, Depends, Request

from .. import config
from ..services import samples
from ..services.ratelimit import limiter
from .deps import client_ip, workspace

router = APIRouter(prefix="/samples", tags=["samples"])


@router.post("/load")
def load_sample(request: Request, workspace_id: uuid.UUID = Depends(workspace)):
    limiter.check(client_ip(request), "sample", config.RATE_UPLOAD_PER_HOUR, 3600, "sample loads")
    return samples.load(workspace_id)
