import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import db
from ..schemas import ComponentType, RelationKind
from ..services import graph
from .deps import workspace

router = APIRouter(prefix="/architecture", tags=["architecture"])


def _edge(e: dict) -> dict:
    if e["origin"] == "user" or e["chunk_id"] is None:
        lines = "added by you"
    else:
        lines = f"p. {e['page']}" if e["page"] else f"L{e['line_start']}–L{e['line_end']}"
    return {
        "id": e["id"], "source": e["source_id"], "target": e["target_id"],
        "relationship": e["kind"], "evidence": e["evidence"],
        "source_document": e["document"], "page": e["page"], "lines": lines,
        "chunk_id": e["chunk_id"], "inferred": e["inferred"], "rationale": e["rationale"],
        "origin": e["origin"],
    }


@router.get("")
def architecture(workspace_id: uuid.UUID = Depends(workspace)):
    with db.connection() as conn:
        nodes, edges = graph.load(conn, workspace_id)
    return {"nodes": nodes, "edges": [_edge(e) for e in edges]}


@router.get("/components/{component_id}")
def component(component_id: uuid.UUID, workspace_id: uuid.UUID = Depends(workspace)):
    with db.connection() as conn:
        nodes, edges = graph.load(conn, workspace_id)
        by_id = {n["id"]: n for n in nodes}
        if component_id not in by_id:
            raise HTTPException(404, "Component not found")
        references = conn.execute(
            "SELECT d.name AS document, ch.page, ch.line_start, ch.line_end, ch.id AS chunk_id, "
            "left(ch.content, 280) AS snippet FROM mentions m "
            "JOIN chunks ch ON ch.id = m.chunk_id JOIN documents d ON d.id = ch.document_id "
            "WHERE m.component_id = %s ORDER BY (m.description <> '') DESC, d.name, ch.position LIMIT 8",
            (component_id,),
        ).fetchall()
    incoming = [_edge(e) for e in edges if e["target_id"] == component_id]
    outgoing = [_edge(e) for e in edges if e["source_id"] == component_id]
    connected = {e["source"] for e in incoming} | {e["target"] for e in outgoing}
    return {
        "component": by_id[component_id],
        "incoming": incoming,
        "outgoing": outgoing,
        "connected": [by_id[i] for i in connected],
        "impacted_if_down": [by_id[i] for i in graph.impacted(component_id, edges)],
        "references": references,
    }


# ---------- editing the map by hand ----------
class ComponentIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    type: ComponentType = "component"
    note: str = Field(default="", max_length=400)


class ComponentPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    type: ComponentType | None = None
    note: str | None = Field(default=None, max_length=400)


class LinkIn(BaseModel):
    source: uuid.UUID
    target: uuid.UUID
    relationship: RelationKind


def _clash(conn, workspace_id, key, ignore=None):
    row = conn.execute(
        "SELECT id FROM components WHERE workspace_id = %s AND name_key = %s", (workspace_id, key)
    ).fetchone()
    if row and row["id"] != ignore:
        raise HTTPException(409, "A component with that name already exists")


@router.post("/components", status_code=201)
def add_component(body: ComponentIn, workspace_id: uuid.UUID = Depends(workspace)):
    name = body.name.strip()
    key = graph.name_key(name)
    if not key:
        raise HTTPException(400, "Give the component a name")
    new_id = uuid.uuid4()
    with db.connection() as conn:
        _clash(conn, workspace_id, key)
        conn.execute(
            "INSERT INTO components (id, workspace_id, name, name_key, type, note, origin) "
            "VALUES (%s, %s, %s, %s, %s, %s, 'user')",
            (new_id, workspace_id, name, key, body.type, body.note.strip()),
        )
        # Adding something by hand brings it back if it was deleted earlier.
        conn.execute("DELETE FROM suppressed WHERE workspace_id = %s AND key = %s", (workspace_id, key))
    return {"id": new_id}


@router.patch("/components/{component_id}")
def edit_component(component_id: uuid.UUID, body: ComponentPatch, workspace_id: uuid.UUID = Depends(workspace)):
    with db.connection() as conn:
        row = conn.execute(
            "SELECT name, name_key, type, note FROM components WHERE id = %s AND workspace_id = %s",
            (component_id, workspace_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Component not found")
        name = (body.name or row["name"]).strip()
        key = graph.name_key(name)
        if not key:
            raise HTTPException(400, "Give the component a name")
        if key != row["name_key"]:
            _clash(conn, workspace_id, key, component_id)
            # Re-extracting the old wording must not bring the old name back.
            graph.suppress(conn, workspace_id, row["name_key"])
        conn.execute(
            "UPDATE components SET name = %s, name_key = %s, type = %s, note = %s, origin = 'user' WHERE id = %s",
            (name, key, body.type or row["type"], row["note"] if body.note is None else body.note.strip(),
             component_id),
        )
    return {"ok": True}


@router.delete("/components/{component_id}", status_code=204)
def delete_component(component_id: uuid.UUID, workspace_id: uuid.UUID = Depends(workspace)):
    with db.connection() as conn:
        row = conn.execute(
            "DELETE FROM components WHERE id = %s AND workspace_id = %s RETURNING name_key",
            (component_id, workspace_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Component not found")
        graph.suppress(conn, workspace_id, row["name_key"])


@router.post("/relationships", status_code=201)
def add_link(body: LinkIn, workspace_id: uuid.UUID = Depends(workspace)):
    if body.source == body.target:
        raise HTTPException(400, "A component cannot link to itself")
    with db.connection() as conn:
        found = conn.execute(
            "SELECT id, name_key FROM components WHERE workspace_id = %s AND id = ANY(%s)",
            (workspace_id, [body.source, body.target]),
        ).fetchall()
        if len(found) != 2:
            raise HTTPException(404, "Component not found")
        same = conn.execute(
            "SELECT 1 FROM relationships WHERE source_id = %s AND target_id = %s AND kind = %s",
            (body.source, body.target, body.relationship),
        ).fetchone()
        if same:
            raise HTTPException(409, "That link already exists")
        new_id = uuid.uuid4()
        conn.execute(
            "INSERT INTO relationships (id, workspace_id, source_id, target_id, kind, origin) "
            "VALUES (%s, %s, %s, %s, %s, 'user')",
            (new_id, workspace_id, body.source, body.target, body.relationship),
        )
        keys = {r["id"]: r["name_key"] for r in found}
        conn.execute(
            "DELETE FROM suppressed WHERE workspace_id = %s AND key = %s",
            (workspace_id, graph.relation_key(keys[body.source], keys[body.target], body.relationship)),
        )
    return {"id": new_id}


@router.delete("/relationships/{relationship_id}", status_code=204)
def delete_link(relationship_id: uuid.UUID, workspace_id: uuid.UUID = Depends(workspace)):
    with db.connection() as conn:
        row = conn.execute(
            "DELETE FROM relationships r USING components s, components t "
            "WHERE r.id = %s AND r.workspace_id = %s AND s.id = r.source_id AND t.id = r.target_id "
            "RETURNING s.name_key AS s, t.name_key AS t, r.kind AS kind",
            (relationship_id, workspace_id),
        ).fetchone()
        if not row:
            raise HTTPException(404, "Link not found")
        graph.suppress(conn, workspace_id, graph.relation_key(row["s"], row["t"], row["kind"]))
