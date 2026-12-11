import io
import json
import zipfile
from pathlib import Path

import pytest

from app.services import connectors, ingestion, readers, samples
from eval.scoring import ABSTAIN, score_one, summarise


# ---------- sample documents and hand-written graph ----------
def test_sample_graph_is_fully_backed_by_document_text():
    items = samples.build()
    spec = json.loads((samples.DIR / "shopflow.graph.json").read_text())
    comps = sum(len(i["graph"].components) for i in items)
    rels = [r for i in items for r in i["graph"].relationships]
    # Nothing in the hand-written spec may be silently dropped by validation.
    assert len(rels) == len(spec["relationships"])
    assert {c["name"] for c in spec["components"]} <= {c.name for i in items for c in i["graph"].components}
    assert comps >= len(spec["components"])
    assert sum(r.inferred for r in rels) == 1 and all(r.rationale for r in rels if r.inferred)


def test_sample_relationship_evidence_is_in_its_chunk():
    from app.services.graph import _flat
    for item in samples.build():
        texts = [_flat(c.content) for c in item["chunks"]]
        for r in item["graph"].relationships:
            assert _flat(r.evidence) in texts[r.chunk]


# ---------- eval set ----------
def test_eval_questions_are_well_formed():
    qs = json.loads((Path(__file__).parents[1] / "eval" / "questions.json").read_text())
    assert len(qs) >= 30 - 1
    assert len({q["id"] for q in qs}) == len(qs)
    for q in qs:
        assert q["abstain"] or (q["must"] and q["source"] in samples.FILES), q["id"]


def answer(text, files=()):
    return {"summary": {"text": text}, "sections": [], "tables": [], "sources": [{"file": f} for f in files]}


def test_scorer_needs_keywords_and_the_right_source():
    q = {"id": "q", "type": "factual", "question": "?", "must": [["24 hours"], ["redis"]], "source": "a.md", "abstain": False}
    assert score_one(q, answer("Kept in Redis for 24 hours", ["a.md"]))["passed"]
    assert not score_one(q, answer("Kept in Redis for 24 hours", ["b.md"]))["passed"]
    assert not score_one(q, answer("Kept for 24 hours", ["a.md"]))["passed"]


def test_scorer_rewards_abstaining_and_punishes_inventing():
    q = {"id": "n", "type": "negative", "question": "?", "must": [], "source": None, "abstain": True, "forbid": ["java"]}
    assert score_one(q, answer("This is not documented in the provided files."))["passed"]
    assert not score_one(q, answer("It is written in Java."))["passed"]
    assert not score_one(q, answer("It is not documented, but probably Java."))["passed"]
    assert ABSTAIN


def test_summary_counts():
    s = summarise([{"type": "a", "passed": True, "source_ok": True}, {"type": "a", "passed": False, "source_ok": True}])
    assert s["score"] == 50 and s["by_type"]["a"] == {"passed": 1, "total": 2}


# ---------- uploads ----------
def test_expand_upload_rejects_unsupported_and_empty():
    with pytest.raises(ingestion.UploadError):
        ingestion.expand_upload("x.exe", b"abc")
    with pytest.raises(ingestion.UploadError):
        ingestion.expand_upload("x.md", b"")


def test_expand_upload_reads_zip_and_skips_hidden_and_unknown():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("docs/a.md", "# A\nhello")
        z.writestr("__MACOSX/b.md", "x")
        z.writestr(".git/c.md", "x")
        z.writestr("bin/tool.exe", "x")
    got = ingestion.expand_upload("bundle.zip", buf.getvalue())
    assert [n for n, _ in got] == ["docs/a.md"]


def test_content_hash_detects_change():
    assert ingestion.content_hash(b"a") == ingestion.content_hash(b"a") != ingestion.content_hash(b"b")


def test_chunks_follow_headings_and_line_numbers():
    pages = [readers.Page(1, "# One\nalpha beta\n\n# Two\ngamma delta")]
    chunks = ingestion.chunk_pages("n.md", pages)
    assert [c.section for c in chunks] == ["One", "Two"]
    assert chunks[0].line_start <= chunks[0].line_end


def test_change_note_lists_added_and_removed():
    note = ingestion._change_note(2, {"a": "Auth"}, {"a": "Auth", "b": "Billing"})
    assert "added Billing" in note and "version 2" in note
    assert "removed Auth" in ingestion._change_note(3, {"a": "Auth"}, {})
    assert ingestion._change_note(1, {}, {"a": "Auth"}) is None


# ---------- connectors ----------
@pytest.mark.parametrize("url,ok", [
    ("https://api.github.com/x", True), ("https://acme.atlassian.net/wiki", True),
    ("https://doc-1.googleusercontent.com/x", True), ("https://evil.example.com", False),
    ("http://api.github.com/x", False), ("https://atlassian.net", False),
    ("https://api.github.com.evil.com/x", False), ("https://169.254.169.254/latest", False),
])
def test_connector_allowlist(url, ok):
    if ok:
        connectors._check(url)
    else:
        with pytest.raises(connectors.ConnectorError):
            connectors._check(url)


def test_github_url_parsing():
    assert connectors.parse_github("https://github.com/o/r") == ("o", "r", None, "")
    assert connectors.parse_github("https://github.com/o/r.git") == ("o", "r", None, "")
    assert connectors.parse_github("https://github.com/o/r/tree/dev/docs/api") == ("o", "r", "dev", "docs/api")
    with pytest.raises(connectors.ConnectorError):
        connectors.parse_github("https://gitlab.com/o/r")


def test_github_fetches_only_readable_docs(monkeypatch):
    calls = []

    def fake_json(url, headers, **kw):
        calls.append(url)
        if url.endswith("/repos/o/r"):
            return {"default_branch": "main"}
        return {"tree": [
            {"path": "README.md", "type": "blob", "size": 10},
            {"path": "node_modules/x/readme.md", "type": "blob", "size": 10},
            {"path": "src/app.py", "type": "blob", "size": 10},
            {"path": "package-lock.json", "type": "blob", "size": 10},
            {"path": "docs", "type": "tree"},
            {"path": "huge.md", "type": "blob", "size": 10**9},
        ]}

    fetched = []
    monkeypatch.setattr(connectors, "_json", fake_json)
    monkeypatch.setattr(connectors, "fetch", lambda url, headers=None, **kw: (fetched.append((url, headers)) or b"content", {}))
    files = connectors.github("https://github.com/o/r", token="tok")
    assert [n for n, _ in files] == ["README.md", "src/app.py"]
    assert all(h and h["Authorization"] == "Bearer tok" for _, h in fetched)


def test_notion_id_and_confluence_validation():
    assert connectors._notion_id("https://www.notion.so/Page-0123456789abcdef0123456789abcdef") == "0123456789abcdef0123456789abcdef"
    with pytest.raises(connectors.ConnectorError):
        connectors._notion_id("https://notion.so/nothing")
    with pytest.raises(connectors.ConnectorError):
        connectors.confluence("https://acme.atlassian.net/wiki/spaces/X/pages/123/T", "", "")
    with pytest.raises(connectors.ConnectorError):
        connectors.confluence("https://evil.com/wiki/spaces/X/pages/123/T", "a@b.c", "t")


def test_google_drive_folder_is_refused_honestly():
    with pytest.raises(connectors.ConnectorError, match="Folders"):
        connectors.google_drive("https://drive.google.com/drive/folders/abcdefghijk")


def test_redirects_to_other_hosts_are_refused():
    handler = connectors._SafeRedirect()
    with pytest.raises(connectors.ConnectorError):
        handler.redirect_request(None, None, 302, "Found", {}, "https://evil.example.com/x")


# ---------- chat answer building ----------
def test_chat_build_response_renumbers_and_drops_bad_cites():
    from app.api import chat
    from app.schemas import Cited, LLMAnswer, Section

    chunks = [
        {"id": "1", "document": "a.md", "page": None, "section": "S", "line_start": 1, "line_end": 2, "content": "alpha"},
        {"id": "2", "document": "b.md", "page": None, "section": "S", "line_start": 3, "line_end": 4, "content": "beta"},
    ]
    result = LLMAnswer(
        summary=Cited(text="Beta first [2]", cites=[2]),
        sections=[Section(title="How", style="bullets", items=[Cited(text="x", cites=[1, 99])])],
        tables=[], code="", code_source=0, code_language="", related_components=[],
    )
    out = chat.build_response(result, {"chunks": chunks, "nodes": [], "focus": [], "edges": [], "impact": {}})
    assert out.summary.cites == [1] and out.sections[0].items[0].cites == [2]
    assert [s.file for s in out.sources] == ["b.md", "a.md"]
    assert "[2]" not in out.summary.text


def test_chat_snapshot_of_half_written_answer():
    from app.api import chat
    snap = chat.snapshot('{"summary": {"text": "The gateway", "cites": []}, "sections": [{"title": "How", "style": "steps", "items": [{"text": "**API Gateway** -> **Auth')
    assert snap["summary"] == "The gateway"
    assert snap["sections"][0]["items"][0].startswith("**API Gateway**")


def test_inferred_edges_are_hedged_in_the_prompt():
    from app.api import chat
    from app.schemas import ChatRequest
    found = {
        "chunks": [{"id": "c", "document": "n.txt", "section": None, "content": "x"}],
        "nodes": [{"id": "a", "name": "Web App"}, {"id": "b", "name": "Order Service"}],
        "focus": [],
        "edges": [{"source_id": "a", "target_id": "b", "kind": "depends_on", "chunk_id": "c",
                   "inferred": True, "rationale": "implied by the gateway routing"}],
        "impact": {},
    }
    prompt = chat.build_prompt(ChatRequest(query="q", history=[]), found)
    assert "likely (inferred, not stated)" in prompt and "implied by the gateway routing" in prompt
