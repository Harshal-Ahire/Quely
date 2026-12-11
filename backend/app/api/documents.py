import uuid
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from .. import config, db
from ..services import ingestion
from ..services.ratelimit import limiter
from .deps import client_ip, workspace

router = APIRouter(prefix="/documents", tags=["documents"])


@router.get("")
def list_documents(workspace_id: uuid.UUID = Depends(workspace)):
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT id, name, size_bytes, status, error, version, change_note, origin, created_at "
            "FROM documents WHERE workspace_id = %s ORDER BY created_at DESC",
            (workspace_id,),
        ).fetchall()
    return {"documents": rows}


def create_documents(
    workspace_id: uuid.UUID, files: list[tuple[str, bytes]], origin: str = "upload"
) -> tuple[list[dict], list[str]]:
    """Store files and queue them. Re-uploading a changed file becomes a new version;
    an identical file is skipped. Shared by uploads, connectors and samples."""
    created: list[dict] = []
    skipped: list[str] = []
    with db.connection() as conn:
        existing = {
            r["name"]: r
            for r in conn.execute(
                "SELECT DISTINCT ON (name) name, content_hash, version, status FROM documents "
                "WHERE workspace_id = %s ORDER BY name, version DESC, created_at DESC",
                (workspace_id,),
            ).fetchall()
        }
        count = conn.execute(
            "SELECT count(*) AS n FROM documents WHERE workspace_id = %s", (workspace_id,)
        ).fetchone()["n"]
        new_names = {n for n, _ in files if n not in existing}
        if count + len(new_names) > config.MAX_DOCS_PER_WORKSPACE:
            raise HTTPException(400, "This workspace has reached its document limit")
        for name, data in files:
            digest = ingestion.content_hash(data)
            previous = existing.get(name)
            if previous and previous["content_hash"] == digest and previous["status"] != "failed":
                skipped.append(f"{name} is unchanged")
                continue
            document_id = uuid.uuid4()
            conn.execute(
                "INSERT INTO documents (id, workspace_id, name, size_bytes, content, content_hash, "
                "version, origin) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                (document_id, workspace_id, name, len(data), data, digest,
                 (previous["version"] + 1) if previous else 1, origin),
            )
            created.append({"id": document_id, "name": name, "status": "queued",
                            "version": (previous["version"] + 1) if previous else 1})
    ingestion.enqueue([d["id"] for d in created])
    return created, skipped


@router.post("/upload", status_code=202)
def upload(
    request: Request,
    files: list[UploadFile] = File(),
    workspace_id: uuid.UUID = Depends(workspace),
):
    limiter.check(client_ip(request), "upload", config.RATE_UPLOAD_PER_HOUR, 3600, "uploads")
    accepted: list[tuple[str, bytes]] = []
    rejected: list[str] = []
    total = 0
    for item in files:
        name = PurePosixPath((item.filename or "file").replace("\\", "/")).name
        data = item.file.read(config.MAX_UPLOAD_BYTES - total + 1)
        total += len(data)
        if total > config.MAX_UPLOAD_BYTES:
            raise HTTPException(413, "Upload is too large")
        try:
            accepted.extend(ingestion.expand_upload(name, data))
        except ingestion.UploadError as exc:
            rejected.append(str(exc))

    if not accepted:
        raise HTTPException(400, "; ".join(rejected) or "No files received")
    if len(accepted) > config.MAX_FILES_PER_UPLOAD:
        raise HTTPException(400, f"Upload at most {config.MAX_FILES_PER_UPLOAD} documents at once")

    created, skipped = create_documents(workspace_id, accepted)
    return {"documents": created, "rejected": rejected, "unchanged": skipped}


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: uuid.UUID, workspace_id: uuid.UUID = Depends(workspace)):
    from ..services import graph

    with db.connection() as conn:
        gone = conn.execute(
            "DELETE FROM documents WHERE id = %s AND workspace_id = %s RETURNING id",
            (document_id, workspace_id),
        ).fetchone()
        if not gone:
            raise HTTPException(404, "Document not found")
        graph.remove_orphans(conn, workspace_id)
