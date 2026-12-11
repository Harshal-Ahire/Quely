"""Pull documents from where they live. Credentials are used for one request and never stored or logged."""
import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import PurePosixPath

from .. import config
from . import readers

ALLOWED_HOSTS = {
    "api.github.com", "raw.githubusercontent.com", "api.notion.com",
    "docs.google.com", "drive.google.com", "drive.usercontent.google.com",
}
SKIP_PARTS = {"node_modules", "vendor", "dist", "build", ".git", "__pycache__", "venv", ".venv"}
SKIP_NAMES = {"package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "go.sum"}
TIMEOUT = 20


class ConnectorError(ValueError):
    pass


def host_allowed(host: str) -> bool:
    host = (host or "").lower()
    return (
        host in ALLOWED_HOSTS
        or (host.endswith(".atlassian.net") and host.count(".") >= 2)
        or (host.endswith(".googleusercontent.com") and host.count(".") >= 2)  # Google's download redirects
    )


def _check(url: str) -> None:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not host_allowed(parts.hostname or ""):
        raise ConnectorError("That address isn't one Quely can connect to.")


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None and urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            new.headers.pop("Authorization", None)  # never send credentials to another host
        return new


_opener = urllib.request.build_opener(_SafeRedirect)


def fetch(url: str, headers: dict | None = None, limit: int | None = None, method: str = "GET",
          body: bytes | None = None) -> tuple[bytes, dict]:
    """The only network call in this module; tests replace it."""
    _check(url)
    limit = limit or config.MAX_FILE_BYTES
    request = urllib.request.Request(url, data=body, method=method, headers={"User-Agent": "Quely", **(headers or {})})
    try:
        with _opener.open(request, timeout=TIMEOUT) as response:
            data = response.read(limit + 1)
            if len(data) > limit:
                raise ConnectorError("A file was larger than the allowed size.")
            return data, dict(response.headers)
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise ConnectorError("Access was refused. Check the token and its permissions.") from exc
        if exc.code == 404:
            raise ConnectorError("Not found. Check the link, or that the token can see it.") from exc
        if exc.code == 429:
            raise ConnectorError("The source is rate-limiting requests. Try again in a minute.") from exc
        raise ConnectorError(f"The source returned an error ({exc.code}).") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ConnectorError("Could not reach the source. Try again in a moment.") from exc


def _json(url: str, headers: dict, **kw):
    data, _ = fetch(url, headers, limit=4 * 1024 * 1024, **kw)
    return json.loads(data)


# ---------------- GitHub ----------------
def parse_github(url: str) -> tuple[str, str, str | None, str]:
    parts = urllib.parse.urlsplit(url.strip())
    if parts.hostname not in ("github.com", "www.github.com"):
        raise ConnectorError("Paste a github.com repository link.")
    seg = [p for p in parts.path.split("/") if p]
    if len(seg) < 2:
        raise ConnectorError("Paste a link like https://github.com/owner/repo")
    owner, repo = seg[0], re.sub(r"\.git$", "", seg[1])
    branch = seg[3] if len(seg) >= 4 and seg[2] == "tree" else None
    prefix = "/".join(seg[4:]) if branch else ""
    return owner, repo, branch, prefix


def github(url: str, token: str = "") -> list[tuple[str, bytes]]:
    owner, repo, branch, prefix = parse_github(url)
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    api = f"https://api.github.com/repos/{owner}/{repo}"
    if not branch:
        branch = _json(api, headers)["default_branch"]
    tree = _json(f"{api}/git/trees/{urllib.parse.quote(branch, safe='')}?recursive=1", headers)
    wanted = []
    for item in tree.get("tree", []):
        path = item.get("path", "")
        p = PurePosixPath(path)
        if item.get("type") != "blob" or p.suffix.lower() not in readers.SUPPORTED:
            continue
        if prefix and not path.startswith(prefix.rstrip("/") + "/"):
            continue
        if SKIP_PARTS & set(p.parts) or p.name in SKIP_NAMES or item.get("size", 0) > config.MAX_FILE_BYTES:
            continue
        wanted.append(item)
    # Documentation first, then everything else.
    wanted.sort(key=lambda i: (PurePosixPath(i["path"]).suffix.lower() not in (".md", ".yaml", ".yml", ".json", ".rst", ".txt"), i["path"]))
    wanted = wanted[: config.MAX_FILES_PER_UPLOAD]
    if not wanted:
        raise ConnectorError("No readable documents were found in that repository.")
    files = []
    for item in wanted:
        raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{urllib.parse.quote(branch, safe='')}/{urllib.parse.quote(item['path'])}"
        data, _ = fetch(raw, headers={"Authorization": f"Bearer {token}"} if token else None)
        if data:
            files.append((item["path"], data))
    return files


# ---------------- Notion ----------------
def _notion_id(value: str) -> str:
    path = urllib.parse.urlsplit(value.strip()).path.rstrip("/").split("/")[-1].lower()
    # The id is the last 32 hex digits of the slug ("My-Page-<id>"); a slug ending in a-f must not leak into it.
    found = re.search(r"([0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12})$", path)
    if not found:
        raise ConnectorError("Paste the link of a Notion page.")
    return found.group(1).replace("-", "")


def _rich(items) -> str:
    return "".join(i.get("plain_text", "") for i in items or [])


def _notion_blocks(page_id: str, headers: dict, depth: int, budget: list[int]) -> list[str]:
    lines, cursor = [], None
    while budget[0] > 0:
        url = f"https://api.notion.com/v1/blocks/{page_id}/children?page_size=100"
        if cursor:
            url += f"&start_cursor={cursor}"
        data = _json(url, headers)
        for block in data.get("results", []):
            budget[0] -= 1
            kind = block.get("type", "")
            body = block.get(kind, {})
            text = _rich(body.get("rich_text"))
            if kind.startswith("heading_"):
                lines.append("#" * int(kind[-1]) + " " + text)
            elif kind in ("bulleted_list_item", "numbered_list_item", "to_do"):
                lines.append("- " + text)
            elif kind == "code":
                lines.append("```\n" + text + "\n```")
            elif kind == "table_row":
                lines.append(" | ".join(_rich(c) for c in body.get("cells", [])))
            elif text:
                lines.append(text)
            if block.get("has_children") and depth < 3:
                lines += _notion_blocks(block["id"], headers, depth + 1, budget)
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")
    return lines


def notion(url: str, token: str) -> list[tuple[str, bytes]]:
    if not token:
        raise ConnectorError("Notion needs an integration token, with the page shared with that integration.")
    page_id = _notion_id(url)
    headers = {"Authorization": f"Bearer {token}", "Notion-Version": "2022-06-28"}
    page = _json(f"https://api.notion.com/v1/pages/{page_id}", headers)
    title = "Notion page"
    for prop in page.get("properties", {}).values():
        if prop.get("type") == "title":
            title = _rich(prop.get("title")) or title
    lines = _notion_blocks(page_id, headers, 0, [600])
    text = f"# {title}\n\n" + "\n\n".join(lines)
    name = re.sub(r"[^\w .-]", "", title).strip()[:60] or "notion-page"
    return [(f"{name}.md", text.encode())]


# ---------------- Confluence ----------------
def confluence(url: str, email: str, token: str) -> list[tuple[str, bytes]]:
    parts = urllib.parse.urlsplit(url.strip())
    if parts.scheme != "https" or not host_allowed(parts.hostname or "") or not (parts.hostname or "").endswith(".atlassian.net"):
        raise ConnectorError("Paste a link to a page on your-site.atlassian.net")
    match = re.search(r"/pages/(\d+)", parts.path)
    if not match:
        raise ConnectorError("Paste the link of a Confluence page (it contains /pages/<number>/).")
    if not email or not token:
        raise ConnectorError("Confluence needs your account email and an API token.")
    auth = base64.b64encode(f"{email}:{token}".encode()).decode()
    headers = {"Authorization": f"Basic {auth}", "Accept": "application/json"}
    base = f"https://{parts.hostname}/wiki/rest/api/content"
    ids = [match.group(1)]
    children = _json(f"{base}/{ids[0]}/child/page?limit=20", headers).get("results", [])
    ids += [c["id"] for c in children]
    files = []
    for page_id in ids[: config.MAX_FILES_PER_UPLOAD]:
        page = _json(f"{base}/{page_id}?expand=body.storage", headers)
        html = page.get("body", {}).get("storage", {}).get("value", "")
        text = readers.html_text(html.encode())
        name = re.sub(r"[^\w .-]", "", page.get("title", page_id)).strip()[:60] or page_id
        if text.strip():
            files.append((f"{name}.md", f"# {page.get('title', name)}\n\n{text}".encode()))
    if not files:
        raise ConnectorError("That page has no readable text.")
    return files


# ---------------- Google Drive (public share links only) ----------------
def google_drive(url: str) -> list[tuple[str, bytes]]:
    parts = urllib.parse.urlsplit(url.strip())
    if parts.hostname not in ("docs.google.com", "drive.google.com"):
        raise ConnectorError("Paste a Google Drive or Google Docs share link.")
    if "/folders/" in parts.path:
        raise ConnectorError("Folders need Google sign-in, which Quely doesn't ask for. Share a single file with 'Anyone with the link'.")
    match = re.search(r"/d/([\w-]{10,})", parts.path) or re.search(r"[?&]id=([\w-]{10,})", parts.query)
    if not match:
        raise ConnectorError("Could not find a file in that link.")
    file_id = match.group(1)
    if parts.hostname == "docs.google.com" and "/document/" in parts.path:
        data, _ = fetch(f"https://docs.google.com/document/d/{file_id}/export?format=txt")
        return [(f"google-doc-{file_id[:8]}.txt", data)]
    if parts.hostname == "docs.google.com" and "/spreadsheets/" in parts.path:
        data, _ = fetch(f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=xlsx")
        return [(f"google-sheet-{file_id[:8]}.xlsx", data)]
    if parts.hostname == "docs.google.com" and "/presentation/" in parts.path:
        data, _ = fetch(f"https://docs.google.com/presentation/d/{file_id}/export/pptx")
        return [(f"google-slides-{file_id[:8]}.pptx", data)]
    data, headers = fetch(f"https://drive.usercontent.google.com/download?id={file_id}&export=download")
    if data[:15].lower().startswith((b"<!doctype html", b"<html")):
        raise ConnectorError("That file isn't public. Set sharing to 'Anyone with the link' and try again.")
    disposition = {k.lower(): v for k, v in headers.items()}.get("content-disposition", "")
    found = re.search(r'filename="?([^";]+)', disposition)
    name = PurePosixPath(found.group(1)).name if found else f"drive-{file_id[:8]}.pdf"
    if PurePosixPath(name).suffix.lower() not in readers.SUPPORTED:
        raise ConnectorError("That file type isn't supported.")
    return [(name, data)]
