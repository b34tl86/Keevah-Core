"""Read a web link, and the pages beneath it, into plain text.

Pure module: no database. All network access goes through an injected fetcher.
"""

import re
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urldefrag, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "Keevah"


class CrawlError(Exception):
    """The start page could not be read. The message is safe to show."""


@dataclass
class FetchResult:
    status: int
    content_type: str
    body: bytes
    final_url: str
    too_large: bool = False


Fetcher = Callable[[str], Awaitable[FetchResult]]


@dataclass
class CrawledPage:
    url: str
    title: str
    text: str


@dataclass
class CrawlResult:
    pages: list[CrawledPage] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)


def httpx_fetcher(timeout: float = 20.0, max_bytes: int = 2_000_000) -> Fetcher:
    async def fetch(url: str) -> FetchResult:
        async with (
            httpx.AsyncClient(
                follow_redirects=True,
                timeout=timeout,
                headers={"User-Agent": USER_AGENT},
            ) as client,
            client.stream("GET", url) as response,
        ):
            chunks: list[bytes] = []
            size = 0
            too_large = False
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    too_large = True
                    break
                chunks.append(chunk)
            return FetchResult(
                status=response.status_code,
                content_type=response.headers.get("content-type", ""),
                body=b"".join(chunks),
                final_url=str(response.url),
                too_large=too_large,
            )

    return fetch


# ---- URLs -------------------------------------------------------------------


def normalise(url: str) -> str:
    """Lower-case scheme and host, no default port, no fragment. Query kept."""
    parts = urlsplit(urldefrag(url.strip())[0])
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        host = f"{host}:{port}"
    return urlunsplit((scheme, host, parts.path or "/", parts.query, ""))


def in_scope(start_url: str, candidate: str) -> bool:
    start, cand = urlsplit(normalise(start_url)), urlsplit(normalise(candidate))
    if cand.scheme not in ("http", "https"):
        return False
    if (start.scheme, start.netloc) != (cand.scheme, cand.netloc):
        return False
    base = start.path.rstrip("/")
    path = cand.path.rstrip("/")
    return base == "" or path == base or path.startswith(base + "/")


def robots_allows(robots_txt: str, url: str) -> bool:
    parser = RobotFileParser()
    parser.parse(robots_txt.splitlines())
    return parser.can_fetch(USER_AGENT, url)


# ---- HTML to text -----------------------------------------------------------

_DROP = {
    "script",
    "style",
    "noscript",
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "svg",
    "template",
}
_VOID = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
_BLOCK = {
    "address",
    "article",
    "blockquote",
    "body",
    "br",
    "dd",
    "details",
    "div",
    "dl",
    "dt",
    "fieldset",
    "figcaption",
    "figure",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "li",
    "main",
    "ol",
    "p",
    "pre",
    "section",
    "summary",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "ul",
}


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.parts: list[str] = []
        self.links: list[str] = []
        self._stack: list[tuple[str, bool]] = []
        self._in_title = False

    def _skipping(self) -> bool:
        return any(flag for _, flag in self._stack)

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if (
            tag == "a"
            and a.get("href")
            and "nofollow" not in a.get("rel", "").lower().split()
        ):
            self.links.append(a["href"])
        if tag == "title":
            self._in_title = True
        if tag in _VOID:
            if tag in _BLOCK:
                self.parts.append("\n")
            return
        marker = (a.get("id", "") + " " + " ".join(a.get("class", "").split())).lower()
        drop = (
            tag in _DROP
            or a.get("aria-hidden", "").lower() == "true"
            or "cookie" in marker
            or "consent" in marker
        )
        self._stack.append((tag, drop))
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in _VOID or tag in ("a",):
            self.handle_starttag(tag, attrs)
            if tag not in _VOID:
                self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break
        if tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title_parts.append(data)
        elif not self._skipping():
            self.parts.append(re.sub(r"\s+", " ", data))


def _parse(html: str) -> _TextParser:
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    return parser


def _clean(parts: list[str]) -> str:
    lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(parts).split("\n"))
    return "\n".join(line for line in lines if line)


def html_to_text(html: str) -> tuple[str, str]:
    parser = _parse(html)
    title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
    return title, _clean(parser.parts)


def _decode(result: FetchResult) -> str:
    match = re.search(r"charset=([\w-]+)", result.content_type, re.IGNORECASE)
    for charset in (match.group(1) if match else None, "utf-8"):
        if charset:
            try:
                return result.body.decode(charset, errors="replace")
            except LookupError:
                continue
    return result.body.decode("utf-8", errors="replace")


# ---- crawl ------------------------------------------------------------------


async def crawl(
    start_url: str,
    fetcher: Fetcher,
    *,
    max_pages: int = 200,
    on_progress: Callable[[int, int], None] | None = None,
) -> CrawlResult:
    start = normalise(start_url)
    parts = urlsplit(start)

    robots_txt = ""
    try:
        robots = await fetcher(f"{parts.scheme}://{parts.netloc}/robots.txt")
        if robots.status == 200 and not robots.too_large:
            robots_txt = robots.body.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - a failing robots.txt means allowed
        robots_txt = ""

    result = CrawlResult()
    visited = {start}
    queue: deque[str] = deque([start])
    discovered = 1
    scope_root = start

    while queue and len(result.pages) < max_pages:
        url = queue.popleft()
        is_start = url == start and not result.pages and not result.skipped
        try:
            fetched = await fetcher(url)
        except Exception as exc:
            if is_start:
                raise CrawlError("Couldn't reach it") from exc
            result.skipped.append((url, "couldn't reach it"))
            continue

        if fetched.status >= 400:
            if is_start:
                raise CrawlError("Couldn't reach it")
            result.skipped.append((url, f"couldn't reach it ({fetched.status})"))
            continue

        final = normalise(fetched.final_url or url)
        if final != url:
            if is_start:
                # The start link itself moved (for example to www.): follow it.
                scope_root = final
                visited.add(final)
            elif not in_scope(scope_root, final):
                result.skipped.append((url, "outside the link"))
                continue
            elif final in visited:
                continue
            else:
                visited.add(final)

        ctype = fetched.content_type.lower()
        if fetched.too_large:
            result.skipped.append((url, "too large"))
            continue
        if "application/pdf" in ctype:
            result.skipped.append((url, "PDF link"))
            continue
        if "html" not in ctype:
            result.skipped.append((url, "not a web page"))
            continue

        parser = _parse(_decode(fetched))
        title = re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()
        result.pages.append(CrawledPage(final, title, _clean(parser.parts)))

        for href in parser.links:
            try:
                link = normalise(urljoin(final, href))
            except ValueError:
                continue
            if link in visited:
                continue
            visited.add(link)
            if not in_scope(scope_root, link):
                result.skipped.append((link, "outside the link"))
                continue
            if robots_txt and not robots_allows(robots_txt, link):
                result.skipped.append((link, "robots.txt"))
                continue
            queue.append(link)
            discovered += 1

        if on_progress:
            on_progress(len(result.pages), discovered)

    return result
