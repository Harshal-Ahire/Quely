import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import config, db
from .api import architecture, chat, connectors, documents, evaluation, samples, share
from .services import llm
from .services.observability import init_sentry, new_request_id, request_id, setup_logging, stats
from .services.ratelimit import RateLimited

setup_logging()
init_sentry()

log = logging.getLogger("quely")
DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.init()

    def purge_loop():
        while True:
            try:
                db.purge_old()
            except Exception:
                log.exception("purge failed")
            time.sleep(3600)

    threading.Thread(target=purge_loop, daemon=True).start()
    yield
    db.close()


class SelectiveGZip(GZipMiddleware):
    """Compression buffers small chunks, which would hold back streamed answers."""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/api/chat/stream":
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


app = FastAPI(title="Quely", lifespan=lifespan)
app.add_middleware(SelectiveGZip, minimum_size=1000)  # the inlined loader keyframes compress ~10x
for router in (documents.router, chat.router, architecture.router, samples.router, connectors.router,
               share.router, evaluation.router):
    app.include_router(router, prefix="/api")


@app.middleware("http")
async def observe(request: Request, call_next):
    """One request id per call, in every log line and in the response header, plus timing."""
    rid = request.headers.get("x-request-id") or new_request_id()
    token = request_id.set(rid)
    started = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        request_id.reset(token)
    elapsed = time.perf_counter() - started
    if request.url.path.startswith("/api/"):
        stats.count("requests")
        if response.status_code >= 500:
            stats.count("errors_5xx")
        stats.timing("api", elapsed)
        if elapsed > 5:
            log.warning("slow request", extra={"path": request.url.path, "seconds": round(elapsed, 1)})
    response.headers["x-request-id"] = rid
    return response


@app.exception_handler(RateLimited)
async def rate_limited(_: Request, exc: RateLimited):
    stats.count("rate_limited")
    return JSONResponse({"detail": exc.message}, 429, headers={"Retry-After": str(exc.retry_after)})


@app.exception_handler(psycopg.Error)
async def db_error(_: Request, exc: psycopg.Error):
    log.exception("database error")
    return JSONResponse({"detail": "Can't reach the database right now. Please try again in a moment."}, 503)


@app.exception_handler(Exception)
async def server_error(_: Request, exc: Exception):
    log.exception("unhandled error")
    return JSONResponse({"detail": "Something went wrong on the server. Please try again."}, 500)


@app.post("/api/workspace/end", status_code=204)
def end_workspace(workspace_id: str):
    """Called when the tab closes, so the session's data is not kept."""
    db.delete_workspace(workspace_id)


@app.get("/api/health")
def health():
    """Cheap check for Render: is the database reachable, and is the model key present?"""
    database = db.ping()
    return {
        "status": "ok" if database else "degraded",
        "database": database,
        "model_configured": bool(config.GEMINI_API_KEY),
        "release": config.RELEASE or None,
    }


@app.get("/api/stats")
def get_stats():
    """Counters and latency percentiles since the last restart. No personal data."""
    return stats.snapshot()


# Production: the same service serves the built React app.
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404)
        return FileResponse(DIST / "index.html")
