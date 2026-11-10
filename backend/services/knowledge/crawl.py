"""Read a web link, and the pages beneath it, into plain text.

Pure module: no database. All network access goes through an injected fetcher.
"""

import asyncio
import ipaddress
import re
import socket
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Protocol
from urllib.parse import unquote, urldefrag, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

USER_AGENT = "Keevah"
MAX_HOPS = 5
UNSAFE = "unsafe address"
BAD_ADDRESS = "That address can't be read"
UNREACHABLE = "Couldn't reach it"
OUTSIDE = "outside the link"  # a redirect the fetcher was told not to follow; never shown or counted
FETCHES_PER_PAGE = 3  # a crawl makes at most this many fetches (robots.txt included) per page it may read

Resolver = Callable[[str], list[str]]


class CrawlError(Exception):
    """The start page could not be read. The message is safe to show."""


@dataclass
class FetchResult:
    status: int
    content_type: str
    body: bytes
    final_url: str
    too_large: bool = False
    blocked: str = ""  # a reason, when the fetcher refused to request a URL


class Fetcher(Protocol):
    def __call__(
        self,
        url: str,
        *,
        may_follow: Callable[[str], bool] | None = None,
        any_type: bool = False,
    ) -> Awaitable[FetchResult]:
        """GET `url`, following redirects.

        `may_follow(next_url)` is asked before each redirect hop; when it says no, nothing more is requested and
        the result is `blocked=OUTSIDE`. The body is read only for HTML responses unless `any_type` (robots.txt).
        """
        ...


@dataclass
class CrawledPage:
    url: str
    title: str
    text: str
    warning: str | None = None  # LITTLE_TEXT when the page looks built by JavaScript


@dataclass
class CrawlResult:
    pages: list[CrawledPage] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)


# ---- safety -----------------------------------------------------------------


def _system_resolver(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def _address_is_unsafe(raw: str) -> bool:
    try:
        ip = ipaddress.ip_address(raw.split("%")[0])
    except ValueError:
        return True
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        not ip.is_global
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or str(ip) == "169.254.169.254"
    )


async def _checked_addresses(
    url: str, resolver: Resolver | None
) -> tuple[str | None, list[str]]:
    """(reason, []) when the URL may not be requested, else (None, the addresses checked, in order).

    The host is resolved once here; callers connect only to the addresses returned.
    """
    try:
        parts = urlsplit(url)
        host = parts.hostname
        _ = parts.port
    except ValueError:
        return UNSAFE, []
    if parts.scheme not in ("http", "https") or not host:
        return UNSAFE, []
    try:
        addresses = [str(ipaddress.ip_address(host))]
    except ValueError:
        try:
            # Resolve the name exactly as it goes on the wire (IDNA), so the check and the request agree.
            wire = httpx.URL(url).raw_host.decode("ascii")
        except (httpx.InvalidURL, UnicodeError):
            return UNSAFE, []
        try:
            addresses = await asyncio.to_thread(resolver or _system_resolver, wire)
        except OSError:
            return "couldn't be found", []
    if not addresses:
        return "couldn't be found", []
    if any(_address_is_unsafe(a) for a in addresses):
        return UNSAFE, []
    return None, list(
        dict.fromkeys(str(ipaddress.ip_address(a.split("%")[0])) for a in addresses)
    )


async def safe_url(url: str, resolver: Resolver | None = None) -> str | None:
    """None when the URL may be requested, otherwise the reason it may not."""
    reason, _ = await _checked_addresses(url, resolver)
    return reason


def _pinned_request(client: httpx.AsyncClient, url: str, address: str) -> httpx.Request:
    """A request for `url` sent to `address` (one already checked), never to a fresh lookup of the name.

    The Host header carries the name, and for https so do TLS SNI and certificate verification.
    """
    target = httpx.URL(url)
    host = target.raw_host.decode("ascii")
    try:
        ipaddress.ip_address(host)
        # A literal address: already what was checked.
        return client.build_request("GET", target)
    except ValueError:
        pass
    host_header = host if target.port is None else f"{host}:{target.port}"
    extensions = {"sni_hostname": host} if target.scheme == "https" else {}
    return client.build_request(
        "GET",
        target.copy_with(host=address),
        headers={"Host": host_header},
        extensions=extensions,
    )


def httpx_fetcher(
    timeout: float = 20.0,
    max_bytes: int = 2_000_000,
    *,
    resolver: Resolver | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Fetcher:
    # One TLS context for the whole fetcher, built without environment settings.
    verify = httpx.create_ssl_context(trust_env=False) if transport is None else True

    @asynccontextmanager
    async def pinned(url: str, addresses: list[str]) -> AsyncIterator[httpx.Response]:
        """The response from the first checked address that connects."""
        for i, address in enumerate(addresses):
            # A client per hop: a connection made for one name is never reused for another name.
            client = httpx.AsyncClient(
                follow_redirects=False,
                timeout=timeout,
                headers={"User-Agent": USER_AGENT},
                transport=transport,
                trust_env=False,  # no environment proxies, no .netrc
                verify=verify,
            )
            try:
                request = _pinned_request(client, url, address)
                response = await client.send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                await client.aclose()
                if i == len(addresses) - 1:
                    raise
                continue
            except BaseException:
                await client.aclose()
                raise
            try:
                yield response
            finally:
                await response.aclose()
                await client.aclose()
            return

    async def fetch(
        url: str,
        *,
        may_follow: Callable[[str], bool] | None = None,
        any_type: bool = False,
    ) -> FetchResult:
        current = url
        for _ in range(MAX_HOPS + 1):
            reason, addresses = await _checked_addresses(current, resolver)
            if reason:
                return FetchResult(0, "", b"", current, blocked=reason)
            async with pinned(current, addresses) as response:
                location = response.headers.get("location")
                if response.status_code in (301, 302, 303, 307, 308) and location:
                    # Joined against the name, not the address.
                    nxt = urljoin(current, location)
                    if may_follow is not None and not may_follow(nxt):
                        return FetchResult(0, "", b"", nxt, blocked=OUTSIDE)
                    current = nxt
                    continue
                content_type = response.headers.get("content-type", "")
                if not any_type and "html" not in content_type.lower():
                    # A PDF, an image, a download: the crawler skips it, so its body is never streamed.
                    return FetchResult(response.status_code, content_type, b"", current)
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
                    content_type=content_type,
                    body=b"".join(chunks),
                    final_url=current,
                    too_large=too_large,
                )
        return FetchResult(0, "", b"", current, blocked="too many redirects")

    return fetch


# ---- URLs -------------------------------------------------------------------


def normalise(url: str) -> str:
    """Lower-case scheme and host, no default port, no fragment or trailing slash.

    Query kept. Raises ValueError for a bad port or host.
    """
    parts = urlsplit(urldefrag(url.strip())[0])
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if ":" in host:
        host = f"[{host}]"
    port = parts.port
    if port and not (
        (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    ):
        host = f"{host}:{port}"
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((scheme, host, path, parts.query, ""))


def _scope_base(path: str) -> str:
    path = path.rstrip("/")
    last = path.rsplit("/", 1)[-1]
    if "." in last:
        path = path.rsplit("/", 1)[0]
    return path


def in_scope(start_url: str, candidate: str) -> bool:
    try:
        start, cand = urlsplit(normalise(start_url)), urlsplit(normalise(candidate))
    except ValueError:
        return False
    if cand.scheme not in ("http", "https"):
        return False
    if (start.scheme, start.netloc) != (cand.scheme, cand.netloc):
        return False
    base = _scope_base(start.path)
    path = cand.path.rstrip("/")
    return base == "" or path == base or path.startswith(base + "/")


def _rebased_scopes(start_url: str, final_url: str) -> list[str]:
    """The scopes after the start link redirected, all on the final URL's scheme and host.

    A link is followed when it is inside either the original scope path or the final URL's, the final one only
    when it isn't broader than the original (an ancestor of it, `/` included). So `/` → `/home` still reads the
    whole site, `/products` → `/products/overview` keeps the siblings, `/products` → `/en/products` reads both,
    and `/products` → `/` reads only `/products`.
    """
    final = urlsplit(final_url)
    original_there = urlunsplit(
        (final.scheme, final.netloc, urlsplit(start_url).path, "", "")
    )
    if in_scope(final_url, original_there):  # the final path is the same or broader
        return [original_there]
    return [original_there, final_url]


def _in_any(scopes: list[str], candidate: str) -> bool:
    return any(in_scope(scope, candidate) for scope in scopes)


def _robots_parser(robots_txt: str) -> RobotFileParser:
    parser = RobotFileParser()
    parser.parse(robots_txt.splitlines())
    return parser


def robots_allows(robots_txt: str, url: str) -> bool:
    return _robots_parser(robots_txt).can_fetch(USER_AGENT, url)


# ---- HTML to text -----------------------------------------------------------

# Never read: code, styling and hidden parts. Cookie banners are dropped by their id or class.
_DROP = {"script", "style", "noscript", "svg", "template"}
# The site's furniture, repeated on every page: only its contact details are kept (see _contact_lines).
_FURNITURE = {"nav", "header", "footer", "aside", "form"}
_VOID = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
}  # fmt: skip
_BLOCK = {
    "address", "article", "blockquote", "body", "br", "dd", "details", "div", "dl",
    "dt", "fieldset", "figcaption", "figure", "h1", "h2", "h3", "h4", "h5", "h6",
    "hr", "li", "main", "ol", "p", "pre", "section", "summary", "table", "tbody",
    "td", "tfoot", "th", "thead", "tr", "ul",
}  # fmt: skip
_IMPLIED_CLOSE = {"p", "li", "td", "th", "tr", "dt", "dd"}
_APP_ROOTS = {"root", "app", "__next", "__nuxt", "___gatsby"}  # where a JavaScript app draws its page

CF_PROTECTION = "/cdn-cgi/l/email-protection"
LITTLE_TEXT = "Little text found: this page may be built with JavaScript, which Keevah can't run"
CONTACT_HEADING = "Contact details:"
FEW_WORDS = 50

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"\+?\(?\d[\d\s().-]{5,}\d")
_YEARS = re.compile(r"^(?:19|20)\d\d\s*-\s*(?:19|20)\d\d$")
_ADDRESS = re.compile(
    r"\b(?:p\.?\s?o\.?\s?box|street|st\.|road|rd\.|avenue|ave\.|boulevard|blvd|lane|suite|floor|building|tower|"
    r"block|plot|district|postcode|zip)(?!\w)",
    re.IGNORECASE,
)


def decode_cfemail(encoded: str) -> str | None:
    """An address hidden by Cloudflare's email protection: hex bytes, each XORed with the first one (the key)."""
    try:
        data = bytes.fromhex(encoded.strip())
    except ValueError:
        return None
    if len(data) < 2:
        return None
    key = data[0]
    try:
        email = unquote(bytes(b ^ key for b in data[1:]).decode("utf-8"))
    except UnicodeDecodeError:
        return None
    return email if _EMAIL.fullmatch(email) else None


def _is_phone(text: str) -> bool:
    for match in _PHONE.finditer(text):
        found = match.group(0).strip()
        digits = sum(ch.isdigit() for ch in found)
        if 7 <= digits <= 15 and not _YEARS.match(found):
            return True
    return False


def _is_contact(line: str) -> bool:
    """An email address, a phone number, or a line that reads like a postal address."""
    if _EMAIL.search(line) or _is_phone(line):
        return True
    return bool(_ADDRESS.search(line)) and any(ch.isdigit() for ch in line) and len(line) <= 200


def _link_target(href: str) -> str | None:
    """The email address or phone number a mailto:, tel: or Cloudflare-protected link points at."""
    href = href.strip()
    lower = href.lower()
    if lower.startswith("mailto:"):
        address = unquote(href[7:].split("?", 1)[0]).strip()
        return address if _EMAIL.fullmatch(address) else None
    if lower.startswith("tel:"):
        number = unquote(href[4:]).strip()
        return number if sum(ch.isdigit() for ch in number) >= 3 else None
    if CF_PROTECTION in lower and "#" in href:
        return decode_cfemail(href.rsplit("#", 1)[1])
    return None


def _already_says(text: str, target: str) -> bool:
    if "@" in target:
        return target.lower() in text.lower()
    digits = "".join(ch for ch in target if ch.isdigit())
    return digits in "".join(ch for ch in text if ch.isdigit())


@dataclass
class _Open:
    tag: str
    dropped: bool = False
    furniture: bool = False
    hidden_email: bool = False  # Cloudflare's "[email protected]" stand-in, already replaced by the address
    target: str | None = None  # a link's email address or phone number
    text_from: int = 0  # where the link's text starts in its output


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title_parts: list[str] = []
        self.parts: list[str] = []
        self.furniture: list[str] = []  # text of the nav, header, footer, aside and forms: only contacts are kept
        self.links: list[str] = []
        self.script_count = 0
        self.script_chars = 0
        self.noscript = False
        self.app_root = False
        self._stack: list[_Open] = []
        self._open: dict[str, int] = {}
        self._skip_depth = 0
        self._furniture_depth = 0
        self._hidden_email_depth = 0
        self._in_title = False
        self._title_done = False
        self._in_script = False

    def _out(self, furniture: bool = False) -> list[str]:
        return self.furniture if furniture or self._furniture_depth else self.parts

    def _pop_to(self, index: int) -> None:
        for item in reversed(self._stack[index:]):
            self._open[item.tag] -= 1
            if item.dropped:
                self._skip_depth -= 1
            if item.furniture:
                self._furniture_depth -= 1
            if item.hidden_email:
                self._hidden_email_depth -= 1
            if item.target and not self._skip_depth:
                # "Email us" keeps the address it points at: "Email us (hr@example.com)".
                out = self._out(item.furniture)
                said = "".join(out[item.text_from:])
                if not _already_says(said, item.target):
                    out.append(f" ({item.target})" if said.strip() else f" {item.target}")
        del self._stack[index:]

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        href = a.get("href", "")
        if (
            tag == "a"
            and href
            and CF_PROTECTION not in href.lower()
            and "nofollow" not in a.get("rel", "").lower().split()
        ):
            self.links.append(href)
        if tag == "script":
            self.script_count += 1
        elif tag == "noscript":
            self.noscript = True
        if a.get("id", "").lower() in _APP_ROOTS:
            self.app_root = True
        if tag in _VOID:
            if tag in _BLOCK:
                self._out().append("\n")
            return
        if tag in _IMPLIED_CLOSE and self._stack and self._stack[-1].tag == tag:
            self._pop_to(len(self._stack) - 1)
        marker = (a.get("id", "") + " " + a.get("class", "")).lower()
        item = _Open(
            tag,
            dropped=(
                tag in _DROP
                or a.get("aria-hidden", "").lower() == "true"
                or "cookie" in marker
                or "consent" in marker
            ),
            furniture=tag in _FURNITURE,
        )
        if tag == "title" and not self._skip_depth and not self._title_done:
            self._in_title = True
        self._in_script = tag == "script"
        visible = not self._skip_depth and not item.dropped
        if a.get("data-cfemail") and visible and not self._hidden_email_depth:
            email = decode_cfemail(a["data-cfemail"])
            if email:
                self._out(item.furniture).append(email)
                item.hidden_email = True
        if tag == "a" and visible:
            item.target = _link_target(href)
            item.text_from = len(self._out(item.furniture))
        self._stack.append(item)
        self._open[tag] = self._open.get(tag, 0) + 1
        if item.dropped:
            self._skip_depth += 1
        if item.furniture:
            self._furniture_depth += 1
        if item.hidden_email:
            self._hidden_email_depth += 1
        if tag in _BLOCK:
            self._out().append("\n")

    def handle_startendtag(self, tag, attrs):
        if tag in _VOID:
            self.handle_starttag(tag, attrs)
        elif tag == "a":
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title" and self._in_title:
            self._in_title = False
            self._title_done = True
        if tag == "script":
            self._in_script = False
        if self._open.get(tag):
            for i in range(len(self._stack) - 1, -1, -1):
                if self._stack[i].tag == tag:
                    self._pop_to(i)
                    break
        if tag in _BLOCK:
            self._out().append("\n")

    def handle_data(self, data):
        if self._in_script:
            self.script_chars += len(data)
        if self._in_title:
            self.title_parts.append(data)
        elif not self._skip_depth and not self._hidden_email_depth:
            self._out().append(re.sub(r"\s+", " ", data))


def _parse(html: str) -> _TextParser:
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    return parser


def _clean(parts: list[str]) -> str:
    lines = (re.sub(r"\s+", " ", line).strip() for line in "".join(parts).split("\n"))
    return "\n".join(line for line in lines if line)


def _title(parser: _TextParser) -> str:
    return re.sub(r"\s+", " ", "".join(parser.title_parts)).strip()


def _contact_lines(parser: _TextParser) -> list[str]:
    """The lines of the site's furniture (header, footer, nav, aside, forms) that hold contact details, once each."""
    return list(dict.fromkeys(line for line in _clean(parser.furniture).split("\n") if _is_contact(line)))


def _with_contacts(text: str, contacts: list[str]) -> str:
    """The page's text, then the contact lines it doesn't already hold, under a heading of their own."""
    extra = [line for line in contacts if line not in text]
    if not extra:
        return text
    return "\n".join(part for part in (text, CONTACT_HEADING, *extra) if part)


def _warning(parser: _TextParser, text: str) -> str | None:
    """LITTLE_TEXT when the page has few words and the marks of one built by JavaScript."""
    if len(text.split()) >= FEW_WORDS:
        return None
    scripted = parser.app_root or parser.noscript or parser.script_count >= 3 or parser.script_chars >= 2000
    return LITTLE_TEXT if scripted else None


def html_to_text(html: str) -> tuple[str, str]:
    parser = _parse(html)
    return _title(parser), _with_contacts(_clean(parser.parts), _contact_lines(parser))


def _read_page(fetched: FetchResult) -> tuple[str, str, list[str], list[str], str | None]:
    """(title, text, links, contact lines from the site's furniture, warning). CPU-bound: the crawler runs it in a
    worker thread."""
    parser = _parse(_decode(fetched))
    text = _clean(parser.parts)
    return _title(parser), text, parser.links, _contact_lines(parser), _warning(parser, text)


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


def _host_key(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


async def crawl(
    start_url: str,
    fetcher: Fetcher,
    *,
    max_pages: int = 200,
    on_progress: Callable[[int, int], None] | None = None,
    page_timeout: float = 30.0,
    resolver: Resolver | None = None,
) -> CrawlResult:
    try:
        start = normalise(start_url)
    except ValueError:
        raise CrawlError(BAD_ADDRESS) from None
    reason = await safe_url(start, resolver)
    if reason:
        raise CrawlError(UNREACHABLE if reason == "couldn't be found" else BAD_ADDRESS)

    robots: dict[str, RobotFileParser] = {}
    fetches_left = FETCHES_PER_PAGE * max_pages

    async def fetch(url: str, **options) -> FetchResult:
        nonlocal fetches_left
        fetches_left -= 1
        return await fetcher(url, **options)

    async def robots_for(url: str) -> RobotFileParser:
        key = _host_key(url)
        if key not in robots:
            text = ""
            try:
                async with asyncio.timeout(page_timeout):
                    fetched = await fetch(f"{key}/robots.txt", any_type=True)
                if (
                    fetched.status == 200
                    and not fetched.too_large
                    and not fetched.blocked
                ):
                    text = fetched.body.decode("utf-8", errors="replace")
            except Exception:  # noqa: BLE001 - a failing robots.txt means allowed
                text = ""
            robots[key] = _robots_parser(text)
        return robots[key]

    result = CrawlResult()
    contacts_seen: set[str] = set()  # the site's footer is on every page: its contact lines are kept once
    visited = {start}
    queue: deque[str] = deque([start])
    state = {"discovered": 1, "scopes": [start]}
    parser = await robots_for(start)
    if not parser.can_fetch(USER_AGENT, start):
        raise CrawlError("That site asks not to be read")

    def may_follow(next_url: str) -> bool:
        return _in_any(state["scopes"], next_url)

    async def visit(url: str, is_start: bool) -> None:
        nonlocal parser
        try:
            async with asyncio.timeout(page_timeout):
                # The start link may redirect anywhere (the scopes are rebased); pages beneath it may not.
                fetched = await fetch(url, may_follow=None if is_start else may_follow)
        except TimeoutError:
            if is_start:
                raise CrawlError(UNREACHABLE) from None
            result.skipped.append((url, "took too long"))
            return
        except Exception as exc:
            if is_start:
                raise CrawlError(UNREACHABLE) from exc
            result.skipped.append((url, "couldn't reach it"))
            return

        if fetched.blocked == OUTSIDE and not is_start:
            return  # it redirected outside the link: not followed, not counted
        if fetched.blocked:
            if is_start:
                raise CrawlError(
                    BAD_ADDRESS if fetched.blocked == UNSAFE else UNREACHABLE
                )
            result.skipped.append((url, fetched.blocked))
            return
        if fetched.status >= 400:
            if is_start:
                raise CrawlError(UNREACHABLE)
            result.skipped.append((url, f"couldn't reach it ({fetched.status})"))
            return

        try:
            final = normalise(fetched.final_url or url)
        except ValueError:
            result.skipped.append((url, UNSAFE))
            return
        if final != url:
            if is_start:
                state["scopes"] = _rebased_scopes(url, final)
                parser = await robots_for(final)
                if not parser.can_fetch(USER_AGENT, final):
                    raise CrawlError("That site asks not to be read")
                visited.add(final)
            elif not _in_any(state["scopes"], final):
                return  # moved outside the link: not followed, not counted
            elif final in visited:
                return
            else:
                visited.add(final)

        ctype = fetched.content_type.lower()
        if fetched.too_large:
            result.skipped.append((url, "too large"))
            return
        if "application/pdf" in ctype:
            result.skipped.append((url, "PDF link"))
            return
        if "html" not in ctype:
            result.skipped.append((url, "not a web page"))
            return

        title, text, links, contacts, warning = await asyncio.to_thread(_read_page, fetched)
        fresh = [line for line in contacts if line not in contacts_seen]
        contacts_seen.update(contacts)
        result.pages.append(CrawledPage(final, title, _with_contacts(text, fresh), warning))

        for href in links:
            try:
                joined = urljoin(final, href)
                if urlsplit(joined).scheme not in ("http", "https"):
                    continue
                link = normalise(joined)
            except ValueError:
                continue
            if link in visited:
                continue
            visited.add(link)
            if not _in_any(state["scopes"], link):
                continue  # nav, footer and social links: never followed, not "skipped"
            if not parser.can_fetch(USER_AGENT, link):
                result.skipped.append((link, "robots.txt"))
                continue
            queue.append(link)
            state["discovered"] += 1

    first = True
    while queue and len(result.pages) < max_pages and fetches_left > 0:
        url = queue.popleft()
        await visit(url, first)
        first = False
        if on_progress:
            on_progress(len(result.pages), state["discovered"])

    return result
