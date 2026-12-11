"""Upload -> extract text -> chunk -> embed -> store -> build graph."""
import hashlib
import io
import logging
import re
import threading
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

from .. import config, db
from . import graph, jobs, llm, readers
from .readers import Page, ReadError

log = logging.getLogger("quely.ingestion")

SUPPORTED = readers.SUPPORTED
CHUNK_CHARS = 1400


class UploadError(ValueError):
    pass


@dataclass
class Chunk:
    page: int | None
    section: str | None
    line_start: int
    line_end: int
    content: str


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------- upload expansion ----------
def expand_upload(name: str, data: bytes) -> list[tuple[str, bytes]]:
    """Return [(filename, bytes)]. Zip members are read in memory, never written to disk."""
    suffix = PurePosixPath(name).suffix.lower()
    if suffix != ".zip":
        if suffix not in SUPPORTED:
            raise UploadError(f"{name}: unsupported file type")
        if not data:
            raise UploadError(f"{name}: file is empty")
        if len(data) > config.MAX_FILE_BYTES:
            raise UploadError(f"{name}: larger than {config.MAX_FILE_BYTES // 1024 // 1024} MB")
        return [(name, data)]

    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise UploadError(f"{name}: not a valid zip file") from exc

    files: list[tuple[str, bytes]] = []
    total = 0
    with archive:
        for info in archive.infolist():
            path = PurePosixPath(info.filename)
            hidden = any(p.startswith(".") or p in ("__MACOSX", "node_modules") for p in path.parts)
            if info.is_dir() or hidden or path.suffix.lower() not in SUPPORTED:
                continue
            if info.flag_bits & 0x1:
                raise UploadError(f"{name}: password-protected zips are not supported")
            with archive.open(info) as member:
                # Bounded read: the size declared in a zip header cannot be trusted.
                content = member.read(config.MAX_FILE_BYTES + 1)
            if len(content) > config.MAX_FILE_BYTES:
                raise UploadError(f"{path.name}: too large")
            total += len(content)
            if total > config.MAX_UPLOAD_BYTES * 2 or len(files) >= config.MAX_FILES_PER_UPLOAD:
                raise UploadError(f"{name}: too much content in one archive")
            if content:
                files.append((str(path), content))
    if not files:
        raise UploadError(f"{name}: no supported documents inside")
    return files


# ---------- chunking ----------
def _heading(line: str, suffix: str) -> str | None:
    stripped = line.strip()
    if suffix in (".md", ".markdown", ".docx", ".txt", ".pdf", ".html", ".htm", ".rst", ".adoc", ".log", ".pptx", ".xlsx") or suffix in readers.IMAGE_TYPES:
        match = re.match(r"^#{1,6}\s+(.+)", stripped)
        if match:
            return match.group(1).strip()
    if suffix in (".txt", ".pdf", ".rst", ".adoc", ".log") and 3 < len(stripped) <= 70 and not stripped.endswith((".", ",", ":", ";")):
        if re.match(r"^\d+(\.\d+)*\.?\s+[A-Z]", stripped) or (stripped.isupper() and " " in stripped):
            return stripped
    if suffix == ".proto":
        match = re.match(r"^(service|message|enum)\s+(\w+)", stripped)
        if match:
            return f"{match.group(1)} {match.group(2)}"
    return None


def chunk_pages(name: str, pages: list[Page]) -> list[Chunk]:
    """Chunks follow headings and paragraphs, and never cross a heading or page."""
    suffix = PurePosixPath(name).suffix.lower()
    chunks: list[Chunk] = []
    section: str | None = None

    for page in pages:
        buffer: list[tuple[int, str]] = []

        def flush() -> None:
            while buffer and not buffer[0][1].strip():
                buffer.pop(0)
            while buffer and not buffer[-1][1].strip():
                buffer.pop()
            text = "\n".join(line for _, line in buffer)
            if text.strip():
                chunks.append(Chunk(page.number, section, buffer[0][0], buffer[-1][0], text))
            buffer.clear()

        in_fence = False
        for number, line in enumerate(page.text.replace("\x00", "").splitlines(), start=1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
            heading = None if in_fence else _heading(line, suffix)
            if heading:
                flush()
                section = heading

            size = sum(len(text) + 1 for _, text in buffer)
            if buffer and size + len(line) > CHUNK_CHARS:
                # Prefer to cut at the last paragraph break.
                breaks = [i for i, (_, text) in enumerate(buffer) if not text.strip() and i > 0]
                carry = buffer[breaks[-1] + 1:] if breaks else []
                if breaks:
                    del buffer[breaks[-1]:]
                flush()
                buffer.extend(carry)
                if sum(len(text) + 1 for _, text in buffer) + len(line) > CHUNK_CHARS:
                    flush()

            if len(line) > CHUNK_CHARS:  # e.g. minified JSON
                flush()
                for i in range(0, len(line), CHUNK_CHARS):
                    chunks.append(Chunk(page.number, section, number, number, line[i:i + CHUNK_CHARS]))
                continue
            buffer.append((number, line))
        flush()
    return chunks


# ---------- pipeline ----------
_workspace_locks: dict[uuid.UUID, threading.Lock] = {}
_locks_guard = threading.Lock()


def _write_lock(workspace_id: uuid.UUID) -> threading.Lock:
    """Reading and model calls run in parallel; only the short write step is serialised per workspace."""
    with _locks_guard:
        return _workspace_locks.setdefault(workspace_id, threading.Lock())


def enqueue(document_ids: list[uuid.UUID]) -> None:
    for document_id in document_ids:
        jobs.submit(process_document, document_id)


def process_document(document_id: uuid.UUID) -> None:
    try:
        _process(document_id)
    except Exception as exc:  # surface the failure on the document
        log.exception("ingestion failed", extra={"document_id": str(document_id)})
        known = isinstance(exc, (UploadError, ReadError, llm.LLMError))
        message = str(exc) if known else "Could not process this file."
        with db.connection() as conn:
            conn.execute(
                "UPDATE documents SET status = 'failed', error = %s WHERE id = %s", (message, document_id)
            )


def _provider_or_none():
    try:
        return llm.get_provider()
    except llm.LLMError:
        return None


def _names_in_documents(conn, workspace_id, name, exclude) -> dict[str, str]:
    rows = conn.execute(
        "SELECT DISTINCT c.name_key, c.name FROM mentions m JOIN chunks ch ON ch.id = m.chunk_id "
        "JOIN documents d ON d.id = ch.document_id JOIN components c ON c.id = m.component_id "
        "WHERE d.workspace_id = %s AND d.name = %s AND d.id <> %s",
        (workspace_id, name, exclude),
    ).fetchall()
    return {r["name_key"]: r["name"] for r in rows}


def _change_note(version: int, before: dict[str, str], after: dict[str, str]) -> str | None:
    if version <= 1:
        return None
    added = [after[k] for k in after if k not in before]
    removed = [before[k] for k in before if k not in after]

    def short(names: list[str]) -> str:
        return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")

    parts = []
    if added:
        parts.append(f"added {short(added)}")
    if removed:
        parts.append(f"removed {short(removed)}")
    return f"Updated to version {version}: " + ("; ".join(parts) if parts else "no change to the architecture") + "."


def _process(document_id: uuid.UUID) -> None:
    with db.connection() as conn:
        doc = conn.execute(
            "UPDATE documents SET status = 'processing' WHERE id = %s "
            "RETURNING workspace_id, name, content, version",
            (document_id,),
        ).fetchone()
    if not doc:
        return

    provider = _provider_or_none()
    pages, warnings = readers.extract_pages(doc["name"], bytes(doc["content"]), provider)
    chunks = chunk_pages(doc["name"], pages)
    if not chunks:
        raise UploadError("No readable text found in this file.")
    if len(chunks) > config.MAX_CHUNKS_PER_DOC:
        raise UploadError("Document is too long for this deployment. Split it into smaller files.")
    if provider is None:
        raise llm.LLMError("The AI service is not configured on this server.")

    vectors: list[list[float]] | list[None]
    try:
        vectors = provider.embed([f"{doc['name']} | {c.section or ''}\n{c.content}" for c in chunks])
    except llm.LLMError as exc:
        vectors = [None] * len(chunks)
        warnings.append(f"Searchable by keywords only: {exc}")
    ids = [uuid.uuid4() for _ in chunks]

    # Slow model calls happen before the write transaction.
    try:
        extraction = graph.extract(provider, doc["name"], chunks)
    except llm.LLMError as exc:
        extraction = graph.GraphData()
        warnings.append(f"Searchable, but the architecture map was not built: {exc}")

    workspace_id = doc["workspace_id"]
    with _write_lock(workspace_id), db.connection() as conn:
        newer = conn.execute(
            "SELECT 1 FROM documents WHERE workspace_id = %s AND name = %s AND version > %s",
            (workspace_id, doc["name"], doc["version"]),
        ).fetchone()
        if newer:  # a later upload of this file already won the race; this one is obsolete
            conn.execute("DELETE FROM documents WHERE id = %s", (document_id,))
            return
        before = _names_in_documents(conn, workspace_id, doc["name"], document_id)
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (id, document_id, workspace_id, position, page, section, "
                "line_start, line_end, content, embedding) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::vector)",
                [
                    (ids[i], document_id, workspace_id, i, c.page, c.section, c.line_start, c.line_end,
                     c.content, llm.to_pgvector(vectors[i]) if vectors[i] is not None else None)
                    for i, c in enumerate(chunks)
                ],
            )
        graph.store(conn, workspace_id, ids, extraction)
        # A newer upload of the same file replaces the old version only after success.
        conn.execute(
            "DELETE FROM documents WHERE workspace_id = %s AND name = %s AND id <> %s AND version < %s",
            (workspace_id, doc["name"], document_id, doc["version"]),
        )
        graph.remove_orphans(conn, workspace_id)
        after = {graph.name_key(c.name): c.name for c in extraction.components}
        conn.execute(
            "UPDATE documents SET status = 'ready', error = %s, change_note = %s WHERE id = %s",
            ("; ".join(warnings) or None, _change_note(doc["version"], before, after), document_id),
        )
