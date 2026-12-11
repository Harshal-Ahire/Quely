import io
import json
import logging
import zipfile

import pytest

from app.services import graph, partial_json, ratelimit, readers
from app.services.llm import explain_error
from app.services.observability import JsonFormatter, Stats
from app.schemas import ExtractedComponent, ExtractedRelationship, Extraction


# ---------- partial JSON (streaming) ----------
def test_partial_json_closes_open_string_and_brackets():
    got = partial_json.parse('{"summary": {"text": "Orders go thr')
    assert got["summary"]["text"].startswith("Orders go thr")


def test_partial_json_complete_document():
    assert partial_json.parse('{"a": [1, 2]}') == {"a": [1, 2]}


def test_partial_json_nothing_usable():
    assert partial_json.parse("") is None
    assert partial_json.parse("hello") is None


def test_partial_json_every_prefix_never_raises():
    text = json.dumps({"summary": {"text": "x y", "cites": [1]}, "sections": [{"title": "T", "items": [{"text": "a"}]}]})
    for i in range(len(text)):
        partial_json.parse(text[:i])


# ---------- friendly errors ----------
@pytest.mark.parametrize("code,message,expected", [
    (400, "User location is not supported for the API use.", "region"),
    (429, "quota exceeded", "limit"),
    (403, "API key not valid", "key"),
    (404, "model not found", "model"),
    (503, "overloaded", "overloaded"),
])
def test_explain_error(code, message, expected):
    assert expected in explain_error(code, message).lower()


# ---------- graph validation ----------
CHUNK = "The Order Service calls the Payment Service to charge the customer. The Payment Service writes to the Payments Database."


def comp(name, chunk=0):
    return ExtractedComponent(name=name, type="service", description="d", chunk=chunk)


def rel(s, t, evidence, inferred=False, rationale="", chunk=0):
    return ExtractedRelationship(source=s, target=t, relationship="calls", evidence=evidence, chunk=chunk,
                                 inferred=inferred, rationale=rationale)


def test_validate_keeps_stated_link_with_verbatim_evidence():
    data = graph.validate(Extraction(
        components=[comp("Order Service"), comp("Payment Service")],
        relationships=[rel("Order Service", "Payment Service", "The Order Service calls the Payment Service to charge")],
    ), [CHUNK])
    assert len(data.relationships) == 1


def test_validate_drops_invented_evidence_and_unknown_components():
    data = graph.validate(Extraction(
        components=[comp("Order Service"), comp("Payment Service"), comp("Ghost Service")],
        relationships=[
            rel("Order Service", "Payment Service", "The Order Service secretly emails the Payment Service"),
            rel("Order Service", "Ghost Service", "The Order Service calls the Payment Service to charge"),
        ],
    ), [CHUNK])
    assert data.relationships == []
    assert [c.name for c in data.components] == ["Order Service", "Payment Service"]


def test_inferred_link_needs_rationale_and_cannot_duplicate_a_stated_pair():
    extraction = Extraction(
        components=[comp("Order Service"), comp("Payment Service"), comp("Payments Database")],
        relationships=[
            rel("Order Service", "Payment Service", "The Order Service calls the Payment Service to charge"),
            rel("Payment Service", "Order Service", "The Order Service calls the Payment Service to charge",
                inferred=True, rationale="the reverse direction is implied by the call"),
            rel("Order Service", "Payments Database", "The Payment Service writes to the Payments Database",
                inferred=True, rationale="orders end up stored through the payment path"),
            rel("Order Service", "Payments Database", "The Payment Service writes to the Payments Database",
                inferred=True, rationale="short"),
        ],
    )
    data = graph.validate(extraction, [CHUNK])
    kinds = [(r.source, r.target, r.inferred) for r in data.relationships]
    assert ("Order Service", "Payment Service", False) in kinds
    assert ("Payment Service", "Order Service", True) not in kinds
    assert kinds.count(("Order Service", "Payments Database", True)) == 1


def test_name_key_merges_spellings():
    assert graph.name_key("Payment-Service") == graph.name_key("payment service") == graph.name_key("PaymentService")


def test_impact_ignores_inferred_edges():
    edges = [
        {"source_id": "a", "target_id": "b", "kind": "calls", "inferred": False},
        {"source_id": "c", "target_id": "a", "kind": "calls", "inferred": True},
    ]
    assert graph.impacted("b", edges) == ["a"]


# ---------- readers ----------
def make_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for k, v in files.items():
            z.writestr(k, v)
    return buf.getvalue()


def test_pptx_reads_slides_and_notes():
    ns = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
    slide = f'<p:sld {ns}><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Gateway sends traffic to Auth</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>'
    notes = f'<p:notes {ns}><p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Mention the cache</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:notes>'
    pages, _ = readers.extract_pages("deck.pptx", make_zip({"ppt/slides/slide1.xml": slide, "ppt/notesSlides/notesSlide1.xml": notes}))
    text = " ".join(p.text for p in pages)
    assert "Gateway sends traffic to Auth" in text and "Mention the cache" in text


def test_html_text_drops_scripts():
    assert "secret" not in readers.html_text(b"<html><script>secret()</script><p>Hello world</p></html>")
    assert "Hello world" in readers.html_text(b"<p>Hello world</p>")


def test_unsupported_image_without_provider_gives_clear_error():
    with pytest.raises(readers.ReadError):
        readers.extract_pages("diagram.png", b"\x89PNG", None)


# ---------- rate limit ----------
def test_rate_limit_blocks_then_allows_after_window():
    now = [0.0]
    lim = ratelimit.Limiter(clock=lambda: now[0])
    for _ in range(3):
        lim.check("ip", "chat", 3, 60, "questions")
    with pytest.raises(ratelimit.RateLimited) as err:
        lim.check("ip", "chat", 3, 60, "questions")
    assert err.value.retry_after >= 1
    lim.check("other-ip", "chat", 3, 60, "questions")  # separate visitor
    now[0] = 61
    lim.check("ip", "chat", 3, 60, "questions")


def test_daily_cap_resets_each_day():
    lim = ratelimit.Limiter()
    lim.daily("2026-12-10", 2)
    lim.daily("2026-12-10", 2)
    with pytest.raises(ratelimit.RateLimited):
        lim.daily("2026-12-10", 2)
    lim.daily("2026-12-11", 2)


# ---------- observability ----------
def test_json_log_line_has_request_id_and_extras():
    record = logging.LogRecord("quely", logging.WARNING, "f", 1, "slow %s", ("request",), None)
    record.path = "/api/x"
    out = json.loads(JsonFormatter().format(record))
    assert out["message"] == "slow request" and out["path"] == "/api/x" and "request_id" in out


def test_stats_percentiles():
    s = Stats()
    for v in (0.1, 0.2, 0.3, 0.4, 1.0):
        s.timing("api", v)
    s.count("requests", 5)
    snap = s.snapshot()
    assert snap["counts"]["requests"] == 5
    assert snap["latency"]["api"]["p50_ms"] == 300


def test_xlsx_rows_become_header_value_lines():
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    workbook = f'<workbook {main} {rel}><sheets><sheet name="Services" sheetId="1" r:id="rId1"/></sheets></workbook>'
    rels = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>'
    strings = f'<sst {main}><si><t>Service</t></si><si><t>Owner</t></si><si><t>Payment Service</t></si><si><t>Payments team</t></si></sst>'
    sheet = (f'<worksheet {main}><sheetData>'
             '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
             '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2" t="s"><v>3</v></c></row>'
             '</sheetData></worksheet>')
    pages, _ = readers.extract_pages("services.xlsx", make_zip({
        "xl/workbook.xml": workbook, "xl/_rels/workbook.xml.rels": rels,
        "xl/sharedStrings.xml": strings, "xl/worksheets/sheet1.xml": sheet}))
    assert "Service: Payment Service; Owner: Payments team" in pages[0].text


def test_docx_headings_and_paragraphs():
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    body = (f'<w:document {w}><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Overview</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>The gateway calls auth.</w:t></w:r></w:p></w:body></w:document>')
    text = readers.docx_text(make_zip({"word/document.xml": body}))
    assert "# Overview" in text and "The gateway calls auth." in text
