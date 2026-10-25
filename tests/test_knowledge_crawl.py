import pytest

from backend.services.knowledge.crawl import (
    CrawlError,
    FetchResult,
    crawl,
    html_to_text,
    in_scope,
    robots_allows,
)

HTML = "text/html; charset=utf-8"


def page(body: str, title: str = "T") -> bytes:
    return (
        f"<html><head><title>{title}</title></head><body>{body}</body></html>".encode()
    )


def make_fetcher(site: dict, redirects: dict | None = None):
    redirects = redirects or {}
    calls: list[str] = []

    async def fetch(url: str) -> FetchResult:
        calls.append(url)
        if url not in site:
            return FetchResult(404, HTML, b"", url)
        status, ctype, body = site[url]
        return FetchResult(status, ctype, body, redirects.get(url, url))

    fetch.calls = calls
    return fetch


def test_in_scope_rules():
    s = "https://acme.ae/products"
    assert in_scope(s, "https://acme.ae/products")
    assert in_scope(s, "https://acme.ae/products/x200?a=1")
    assert not in_scope(s, "https://acme.ae/productsx")
    assert not in_scope(s, "https://acme.ae/about")
    assert not in_scope(s, "https://www.acme.ae/products")
    assert not in_scope(s, "http://acme.ae/products")
    assert in_scope("https://acme.ae", "https://acme.ae/anything/here")
    assert in_scope("https://acme.ae/products/", "https://acme.ae/products/a")


def test_robots_allows():
    txt = "User-agent: *\nDisallow: /private\n"
    assert not robots_allows(txt, "https://acme.ae/private/x")
    assert robots_allows(txt, "https://acme.ae/public")


async def test_reads_the_start_page_and_pages_beneath_it():
    site = {
        "https://acme.ae/products": (
            200,
            HTML,
            page(
                '<a href="/products/x200">x</a><a href="/about">a</a>'
                '<a href="https://cdn.acme.ae/products/y">c</a><p>Products</p>'
            ),
        ),
        "https://acme.ae/products/x200": (200, HTML, page("<p>X200</p>")),
        "https://acme.ae/about": (200, HTML, page("<p>About</p>")),
    }
    result = await crawl("https://acme.ae/products", make_fetcher(site))
    assert [p.url for p in result.pages] == [
        "https://acme.ae/products",
        "https://acme.ae/products/x200",
    ]
    reasons = dict(result.skipped)
    assert reasons["https://acme.ae/about"] == "outside the link"
    assert reasons["https://cdn.acme.ae/products/y"] == "outside the link"


async def test_respects_robots_txt():
    site = {
        "https://acme.ae/robots.txt": (
            200,
            "text/plain",
            b"User-agent: *\nDisallow: /products/private\n",
        ),
        "https://acme.ae/products": (
            200,
            HTML,
            page('<a href="/products/private">p</a><a href="/products/ok">o</a>'),
        ),
        "https://acme.ae/products/ok": (200, HTML, page("ok")),
        "https://acme.ae/products/private": (200, HTML, page("secret")),
    }
    f = make_fetcher(site)
    result = await crawl("https://acme.ae/products", f)
    assert dict(result.skipped)["https://acme.ae/products/private"] == "robots.txt"
    assert "https://acme.ae/products/private" not in f.calls
    assert f.calls.count("https://acme.ae/robots.txt") == 1


async def test_missing_robots_means_allowed():
    site = {"https://acme.ae/": (200, HTML, page("hi"))}
    result = await crawl("https://acme.ae/", make_fetcher(site))
    assert len(result.pages) == 1


async def test_stops_at_the_page_cap_breadth_first():
    links = "".join(f'<a href="/p{i}">x</a>' for i in range(10))
    site = {"https://acme.ae/": (200, HTML, page(links))}
    for i in range(10):
        site[f"https://acme.ae/p{i}"] = (
            200,
            HTML,
            page(f'<p>{i}</p><a href="/deep{i}">d</a>'),
        )
        site[f"https://acme.ae/deep{i}"] = (200, HTML, page("deep"))
    result = await crawl("https://acme.ae/", make_fetcher(site), max_pages=3)
    assert [p.url for p in result.pages] == [
        "https://acme.ae/",
        "https://acme.ae/p0",
        "https://acme.ae/p1",
    ]


async def test_pdf_links_are_counted_as_skipped():
    site = {
        "https://acme.ae/": (
            200,
            HTML,
            page('<a href="/a.pdf">a</a><a href="/b">b</a>'),
        ),
        "https://acme.ae/a.pdf": (200, "application/pdf", b"%PDF"),
        "https://acme.ae/b": (200, "image/png", b"x"),
    }
    result = await crawl("https://acme.ae/", make_fetcher(site))
    reasons = dict(result.skipped)
    assert reasons["https://acme.ae/a.pdf"] == "PDF link"
    assert reasons["https://acme.ae/b"] == "not a web page"


async def test_redirect_off_scope_is_skipped():
    site = {
        "https://acme.ae/": (200, HTML, page('<a href="/go">g</a>')),
        "https://acme.ae/go": (200, HTML, page("elsewhere")),
    }
    f = make_fetcher(site, {"https://acme.ae/go": "https://other.com/x"})
    result = await crawl("https://acme.ae/", f)
    assert [p.url for p in result.pages] == ["https://acme.ae/"]
    assert "https://acme.ae/go" in dict(result.skipped)


async def test_boilerplate_is_dropped():
    body = (
        "<nav>MENUTEXT</nav><header>HEADERTEXT</header>"
        '<div class="cookie-banner">COOKIETEXT</div><div id="consent-x">CONSENT</div>'
        '<div aria-hidden="true">HIDDEN</div><script>var a=1;</script><style>p{}</style>'
        "<main><h1>Welcome</h1><p>Main   text\n here</p></main><footer>FOOTERTEXT</footer>"
    )
    title, text = html_to_text(page(body, "Acme Home").decode())
    assert title == "Acme Home"
    assert "Main text here" in text
    for gone in (
        "MENUTEXT",
        "HEADERTEXT",
        "COOKIETEXT",
        "CONSENT",
        "HIDDEN",
        "FOOTERTEXT",
        "var a",
    ):
        assert gone not in text


async def test_nofollow_links_are_not_followed():
    site = {
        "https://acme.ae/": (200, HTML, page('<a rel="nofollow ugc" href="/n">n</a>')),
        "https://acme.ae/n": (200, HTML, page("n")),
    }
    f = make_fetcher(site)
    result = await crawl("https://acme.ae/", f)
    assert len(result.pages) == 1
    assert "https://acme.ae/n" not in f.calls


async def test_query_kept_fragment_dropped_and_no_duplicates():
    site = {
        "https://acme.ae/": (
            200,
            HTML,
            page(
                '<a href="/a?x=1#top">1</a><a href="/a?x=1">2</a><a href="/a?x=2">3</a>'
            ),
        ),
        "https://acme.ae/a?x=1": (200, HTML, page("one")),
        "https://acme.ae/a?x=2": (200, HTML, page("two")),
    }
    result = await crawl("https://acme.ae/", make_fetcher(site))
    assert sorted(p.url for p in result.pages) == [
        "https://acme.ae/",
        "https://acme.ae/a?x=1",
        "https://acme.ae/a?x=2",
    ]


async def test_error_status_beneath_start_is_skipped():
    site = {
        "https://acme.ae/": (200, HTML, page('<a href="/gone">g</a>')),
        "https://acme.ae/gone": (404, HTML, b""),
    }
    result = await crawl("https://acme.ae/", make_fetcher(site))
    assert dict(result.skipped)["https://acme.ae/gone"] == "couldn't reach it (404)"


async def test_empty_page_is_still_returned():
    site = {"https://acme.ae/": (200, HTML, page("<script>x</script>"))}
    result = await crawl("https://acme.ae/", make_fetcher(site))
    assert result.pages[0].text == ""


async def test_progress_reports_read_and_discovered():
    site = {
        "https://acme.ae/": (200, HTML, page('<a href="/a">a</a><a href="/b">b</a>')),
        "https://acme.ae/a": (200, HTML, page("a")),
        "https://acme.ae/b": (200, HTML, page("b")),
    }
    seen = []
    await crawl(
        "https://acme.ae/",
        make_fetcher(site),
        on_progress=lambda r, d: seen.append((r, d)),
    )
    assert seen == [(1, 3), (2, 3), (3, 3)]


async def test_unreachable_start_page_raises_a_plain_error():
    site = {"https://acme.ae/": (503, HTML, b"")}
    with pytest.raises(CrawlError, match="Couldn't reach it"):
        await crawl("https://acme.ae/", make_fetcher(site))


async def test_failing_fetcher_on_start_raises_a_plain_error():
    async def boom(url):
        raise OSError("down")

    with pytest.raises(CrawlError, match="Couldn't reach it"):
        await crawl("https://acme.ae/", boom)
