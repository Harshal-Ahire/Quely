"""Turn files into readable pages: text formats, Office files, scans and diagrams."""
import io
import logging
import re
import zipfile
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import PurePosixPath
from xml.etree import ElementTree

from .. import config

log = logging.getLogger("quely.readers")

IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}
OFFICE = {".docx", ".pptx", ".xlsx"}
TEXT = {
    ".md", ".markdown", ".txt", ".rst", ".adoc", ".log", ".yaml", ".yml", ".json", ".xml", ".toml", ".ini",
    ".cfg", ".conf", ".csv", ".tsv", ".html", ".htm", ".proto", ".graphql", ".gql", ".sql", ".tf",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".go", ".rs", ".rb", ".cs", ".kt", ".php", ".sh",
}
SUPPORTED = TEXT | OFFICE | {".pdf"} | set(IMAGE_TYPES)

PAGE_PROMPT = (
    "Transcribe every piece of text on this page exactly as written, keeping headings on their own "
    "lines. If there is a diagram, flowchart or architecture drawing, describe it in plain sentences, "
    "one sentence per arrow or connection, for example 'API Gateway sends requests to Auth Service', "
    "using the exact labels shown. Do not guess unreadable words and do not add anything that is not visible."
)
XML_LIMIT = 20 * 1024 * 1024


class ReadError(ValueError):
    """The file cannot be read. The message is shown to the person."""


@dataclass
class Page:
    number: int | None
    text: str


# ---------- helpers ----------
def _member(archive: zipfile.ZipFile, name: str, limit: int = XML_LIMIT) -> bytes:
    with archive.open(name) as handle:
        data = handle.read(limit + 1)
    if len(data) > limit or b"<!DOCTYPE" in data[:2048]:
        raise ReadError("This file is too large or unsafe to read.")
    return data


def _iter(element, name: str):
    """Elements by local name, ignoring the XML namespace (ElementTree's iter() has no wildcard)."""
    return (e for e in element.iter() if isinstance(e.tag, str) and e.tag.rsplit("}", 1)[-1] == name)


def _text_of(element) -> str:
    return "".join(node.text or "" for node in _iter(element, "t"))


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


# ---------- HTML ----------
class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self.skip = 0
        self.heading = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.heading = int(tag[1])
            self.lines.append("")
        elif tag in ("p", "div", "li", "tr", "br", "section", "pre", "table"):
            self.lines.append("")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript"):
            self.skip = max(0, self.skip - 1)
        elif len(tag) == 2 and tag[0] == "h" and tag[1].isdigit():
            self.heading = 0

    def handle_data(self, data):
        data = " ".join(data.split())
        if data and not self.skip:
            self.lines.append(f"{'#' * self.heading + ' ' if self.heading else ''}{data}")


def html_text(data: bytes | str) -> str:
    text = data if isinstance(data, str) else _decode(data)
    reader = _Reader()
    reader.feed(text[: 5 * 1024 * 1024])
    return "\n".join(reader.lines)


# ---------- Office ----------
def docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            root = ElementTree.fromstring(_member(archive, "word/document.xml"))
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ReadError("This is not a valid Word file.") from exc
    lines = []
    for paragraph in _iter(root, "p"):
        text = _text_of(paragraph).strip()
        style = paragraph.find("{*}pPr/{*}pStyle")
        if text and style is not None and next(iter(style.attrib.values()), "").lower().startswith("heading"):
            text = f"# {text}"
        lines.extend([text, ""])
    return "\n".join(lines)


def pptx_pages(data: bytes) -> list[Page]:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ReadError("This is not a valid PowerPoint file.") from exc
    with archive:
        def numbered(prefix: str) -> dict[int, str]:
            found = {}
            for name in archive.namelist():
                match = re.fullmatch(rf"{prefix}(\d+)\.xml", name)
                if match:
                    found[int(match.group(1))] = name
            return found

        slides, notes = numbered("ppt/slides/slide"), numbered("ppt/notesSlides/notesSlide")
        pages = []
        for number in sorted(slides):
            root = ElementTree.fromstring(_member(archive, slides[number]))
            paragraphs = [t for p in _iter(root, "p") if (t := _text_of(p).strip())]
            if paragraphs:
                paragraphs[0] = f"# {paragraphs[0]}"
            if number in notes:
                note_root = ElementTree.fromstring(_member(archive, notes[number]))
                spoken = [t for p in _iter(note_root, "p") if (t := _text_of(p).strip()) and not t.isdigit()]
                if spoken:
                    paragraphs += ["", "Speaker notes:"] + spoken
            if paragraphs:
                pages.append(Page(number, "\n".join(paragraphs)))
    if not pages:
        raise ReadError("No text found in this presentation.")
    return pages


def _column(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref or "")
    value = 0
    for char in letters.group(0) if letters else "A":
        value = value * 26 + ord(char) - 64
    return value


def xlsx_pages(data: bytes, max_rows: int = 3000) -> list[Page]:
    """One page per sheet. The first row is treated as headers: 'Header: value; Header: value'."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ReadError("This is not a valid Excel file.") from exc
    with archive:
        names = set(archive.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ElementTree.fromstring(_member(archive, "xl/sharedStrings.xml"))
            shared = [_text_of(si) for si in _iter(root, "si")]

        sheets: list[tuple[str, str]] = []
        workbook = ElementTree.fromstring(_member(archive, "xl/workbook.xml"))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for rel in ElementTree.fromstring(_member(archive, "xl/_rels/workbook.xml.rels")):
                rels[rel.get("Id")] = rel.get("Target", "")
        rid_key = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
        for index, sheet in enumerate(_iter(workbook, "sheet"), start=1):
            target = rels.get(sheet.get(rid_key), f"worksheets/sheet{index}.xml").lstrip("/")
            path = target if target.startswith("xl/") else f"xl/{target}"
            if path in names:
                sheets.append((sheet.get("name") or f"Sheet{index}", path))

        pages = []
        for number, (title, path) in enumerate(sheets, start=1):
            rows: list[dict[int, str]] = []
            for row in _iter(ElementTree.fromstring(_member(archive, path)), "row"):
                cells = {}
                for cell in _iter(row, "c"):
                    kind = cell.get("t")
                    if kind == "inlineStr":
                        value = _text_of(cell)
                    else:
                        raw = cell.findtext("{*}v") or ""
                        value = shared[int(raw)] if kind == "s" and raw.isdigit() and int(raw) < len(shared) else raw
                    if value.strip():
                        cells[_column(cell.get("r", ""))] = value.strip()[:300]
                if cells:
                    rows.append(cells)
                if len(rows) > max_rows:
                    break
            if not rows:
                continue
            header = rows[0]
            lines = [f"# {title}", "Columns: " + ", ".join(header[c] for c in sorted(header)), ""]
            for cells in rows[1:]:
                lines.append("; ".join(f"{header.get(c, f'Column {c}')}: {v}" for c, v in sorted(cells.items())))
            pages.append(Page(number, "\n".join(lines)))
    if not pages:
        raise ReadError("No data found in this spreadsheet.")
    return pages


# ---------- scans and diagrams ----------
def describe(provider, data: bytes, mime: str) -> str:
    return provider.describe_image(data, mime, PAGE_PROMPT)


def image_pages(provider, name: str, data: bytes) -> list[Page]:
    mime = IMAGE_TYPES[PurePosixPath(name).suffix.lower()]
    text = describe(provider, data, mime).strip()
    if not text:
        raise ReadError("Nothing readable was found in this image.")
    return [Page(None, f"# {PurePosixPath(name).stem}\n{text}")]


def pdf_pages(provider, data: bytes) -> tuple[list[Page], list[str]]:
    """Text pages are read directly. Scanned pages and pages dominated by a figure are read by the model."""
    import fitz  # PyMuPDF

    pages: list[Page] = []
    warnings: list[str] = []
    budget = config.MAX_VISION_PAGES
    skipped = 0
    with fitz.open(stream=data, filetype="pdf") as pdf:
        if pdf.needs_pass:
            raise ReadError("PDF is password protected")
        for index, page in enumerate(pdf, start=1):
            text = page.get_text("text", sort=True)
            area = max(page.rect.width * page.rect.height, 1)
            figure = sum(
                (b[2] - b[0]) * (b[3] - b[1])
                for b in (info.get("bbox", (0, 0, 0, 0)) for info in page.get_image_info())
            ) / area
            needs_eyes = len(text.strip()) < 40 or (figure > 0.25 and len(text.strip()) < 1500)
            if needs_eyes and provider is not None:
                if budget <= 0:
                    skipped += 1
                else:
                    budget -= 1
                    try:
                        zoom = 144 / 72 if max(page.rect.width, page.rect.height) < 900 else 1.5
                        png = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png")
                        seen = describe(provider, png, "image/png").strip()
                        if seen:
                            label = "Page text (scanned)" if len(text.strip()) < 40 else "Figure on this page"
                            text = seen if len(text.strip()) < 40 else f"{text}\n\n{label}:\n{seen}"
                    except Exception as exc:  # one bad page must not lose the document
                        log.warning("page %s could not be read as an image: %s", index, exc)
                        warnings.append(f"Page {index} could not be read.")
            pages.append(Page(index, text))
    if skipped:
        warnings.append(f"{skipped} scanned or image-only pages were skipped (limit is {config.MAX_VISION_PAGES} per file).")
    return pages, warnings


# ---------- entry point ----------
def extract_pages(name: str, data: bytes, provider=None) -> tuple[list[Page], list[str]]:
    """Returns (pages, warnings). `provider` is only needed for scans and images."""
    suffix = PurePosixPath(name).suffix.lower()
    if suffix == ".pdf":
        return pdf_pages(provider, data)
    if suffix in IMAGE_TYPES:
        if provider is None:
            raise ReadError("Reading images needs the AI service, which is not available.")
        return image_pages(provider, name, data), []
    if suffix == ".docx":
        return [Page(None, docx_text(data))], []
    if suffix == ".pptx":
        return pptx_pages(data), []
    if suffix == ".xlsx":
        return xlsx_pages(data), []
    if suffix in (".html", ".htm"):
        return [Page(None, html_text(data))], []
    return [Page(None, _decode(data))], []
