"""Sample documents and a hand-written graph, so a visitor sees Quely work in seconds.

The graph is validated against the document text with the same rules as model output
(evidence must appear in the chunk), so nothing here needs a model call to load.
Embeddings are added in the background; keyword search works straight away."""
import json
import logging
import uuid
from pathlib import Path

from .. import db
from ..schemas import ExtractedComponent, ExtractedRelationship, Extraction
from . import graph, ingestion, jobs, llm, readers

log = logging.getLogger("quely.samples")
DIR = Path(__file__).resolve().parents[1] / "samples"
FILES = ["shopflow-architecture.md", "shopflow-openapi.yaml", "payments-runbook.md", "onboarding-notes.txt"]


def _chunks(name: str, data: bytes):
    pages, _ = readers.extract_pages(name, data, None)
    return ingestion.chunk_pages(name, pages)


def _locate(chunks, phrase: str) -> int | None:
    wanted = graph._flat(phrase)
    for i, c in enumerate(chunks):
        if wanted in graph._flat(c.content):
            return i
    return None


def build() -> list[dict]:
    """[{name, data, chunks, graph}] for every sample file."""
    spec = json.loads((DIR / "shopflow.graph.json").read_text())
    out = []
    for name in FILES:
        data = (DIR / name).read_bytes()
        chunks = _chunks(name, data)
        comps, rels = [], []
        for c in spec["components"]:
            index = _locate(chunks, c["find"]) if c["doc"] == name else None
            if index is not None:
                comps.append(ExtractedComponent(name=c["name"], type=c["type"], description=c["description"], chunk=index))
        for r in spec["relationships"]:
            index = _locate(chunks, r["evidence"]) if r["doc"] == name else None
            if index is not None:
                rels.append(ExtractedRelationship(
                    source=r["source"], target=r["target"], relationship=r["relationship"],
                    evidence=r["evidence"], chunk=index, inferred=r["inferred"], rationale=r["rationale"],
                ))
        # Relationships need their components mentioned in the same document's chunk list.
        present = {graph.name_key(c.name) for c in comps}
        for r in rels:
            for end in (r.source, r.target):
                if graph.name_key(end) not in present:
                    comps.append(ExtractedComponent(name=end, type="component", description="", chunk=r.chunk))
                    present.add(graph.name_key(end))
        data_graph = graph.validate(Extraction(components=comps, relationships=rels), [c.content for c in chunks])
        out.append({"name": name, "data": data, "chunks": chunks, "graph": data_graph})
    return out


def load(workspace_id: uuid.UUID) -> dict:
    """Add the sample documents to a workspace. Safe to call twice."""
    items = build()
    added = []
    with db.connection() as conn:
        have = {r["name"] for r in conn.execute(
            "SELECT name FROM documents WHERE workspace_id = %s", (workspace_id,)).fetchall()}
        for item in items:
            if item["name"] in have:
                continue
            doc_id = uuid.uuid4()
            conn.execute(
                "INSERT INTO documents (id, workspace_id, name, size_bytes, content, content_hash, version, origin, status) "
                "VALUES (%s, %s, %s, %s, %s, %s, 1, 'sample', 'ready')",
                (doc_id, workspace_id, item["name"], len(item["data"]), item["data"],
                 ingestion.content_hash(item["data"])),
            )
            ids = [uuid.uuid4() for _ in item["chunks"]]
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks (id, document_id, workspace_id, position, page, section, line_start, line_end, content) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    [(ids[i], doc_id, workspace_id, i, c.page, c.section, c.line_start, c.line_end, c.content)
                     for i, c in enumerate(item["chunks"])],
                )
            graph.store(conn, workspace_id, ids, item["graph"])
            added.append(doc_id)
    if added:
        jobs.submit(embed_missing, workspace_id)
    return {"added": len(added), "documents": len(items)}


def embed_missing(workspace_id: uuid.UUID) -> None:
    """Fill in vectors after the sample is already usable. Failure only means keyword search."""
    with db.connection() as conn:
        rows = conn.execute(
            "SELECT ch.id, d.name, ch.section, ch.content FROM chunks ch JOIN documents d ON d.id = ch.document_id "
            "WHERE ch.workspace_id = %s AND ch.embedding IS NULL ORDER BY ch.document_id, ch.position",
            (workspace_id,),
        ).fetchall()
    if not rows:
        return
    try:
        vectors = llm.get_provider().embed([f"{r['name']} | {r['section'] or ''}\n{r['content']}" for r in rows])
    except llm.LLMError:
        log.warning("sample embeddings skipped")
        return
    with db.connection() as conn, conn.cursor() as cur:
        cur.executemany(
            "UPDATE chunks SET embedding = %s::vector WHERE id = %s",
            [(llm.to_pgvector(v), r["id"]) for v, r in zip(vectors, rows)],
        )
