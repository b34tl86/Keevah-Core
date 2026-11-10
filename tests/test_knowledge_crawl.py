import asyncio
import time

import httpx
import pytest

from backend.services.knowledge.crawl import (
    CrawlError,
    FetchResult,
    crawl,
    html_to_text,
    httpx_fetcher,
    in_scope,
    robots_allows,
    safe_url,
)

HTML = "text/html; charset=utf-8"


def public(host):
    return ["93.184.216.34"]


async def run(start, fetcher, **kw):
    kw.setdefault("resolver", public)
    return await crawl(start, fetcher, **kw)


def page(body: str, title: str = "T") -> bytes:
    return (
        f"<html><head><title>{title}</title></head><body>{body}</body></html>".encode()
    )


def make_fetcher(site: dict, redirects: dict | None = None):
    redirects = redirects or {}
    calls: list[str] = []

    async def fetch(url: str, **_) -> FetchResult:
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
    f = make_fetcher(site)
    result = await run("https://acme.ae/products", f)
    assert [p.url for p in result.pages] == [
        "https://acme.ae/products",
        "https://acme.ae/products/x200",
    ]
    # Links outside the given URL are simply not followed: not fetched, not "skipped".
    assert result.skipped == []
    assert "https://acme.ae/about" not in f.calls
    assert "https://cdn.acme.ae/products/y" not in f.calls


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
    result = await run("https://acme.ae/products", f)
    assert dict(result.skipped)["https://acme.ae/products/private"] == "robots.txt"
    assert "https://acme.ae/products/private" not in f.calls
    assert f.calls.count("https://acme.ae/robots.txt") == 1


async def test_missing_robots_means_allowed():
    site = {"https://acme.ae/": (200, HTML, page("hi"))}
    result = await run("https://acme.ae/", make_fetcher(site))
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
    result = await run("https://acme.ae/", make_fetcher(site), max_pages=3)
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
    result = await run("https://acme.ae/", make_fetcher(site))
    reasons = dict(result.skipped)
    assert reasons["https://acme.ae/a.pdf"] == "PDF link"
    assert reasons["https://acme.ae/b"] == "not a web page"


async def test_redirect_off_scope_is_ignored():
    site = {
        "https://acme.ae/": (200, HTML, page('<a href="/go">g</a>')),
        "https://acme.ae/go": (200, HTML, page("elsewhere")),
    }
    f = make_fetcher(site, {"https://acme.ae/go": "https://other.com/x"})
    result = await run("https://acme.ae/", f)
    assert [p.url for p in result.pages] == ["https://acme.ae/"]
    assert result.skipped == []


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
    result = await run("https://acme.ae/", f)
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
    result = await run("https://acme.ae/", make_fetcher(site))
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
    result = await run("https://acme.ae/", make_fetcher(site))
    assert dict(result.skipped)["https://acme.ae/gone"] == "couldn't reach it (404)"


async def test_empty_page_is_still_returned():
    site = {"https://acme.ae/": (200, HTML, page("<script>x</script>"))}
    result = await run("https://acme.ae/", make_fetcher(site))
    assert result.pages[0].text == ""


async def test_progress_reports_read_and_discovered():
    site = {
        "https://acme.ae/": (200, HTML, page('<a href="/a">a</a><a href="/b">b</a>')),
        "https://acme.ae/a": (200, HTML, page("a")),
        "https://acme.ae/b": (200, HTML, page("b")),
    }
    seen = []
    await run(
        "https://acme.ae/",
        make_fetcher(site),
        on_progress=lambda r, d: seen.append((r, d)),
    )
    assert seen == [(1, 3), (2, 3), (3, 3)]


async def test_unreachable_start_page_raises_a_plain_error():
    site = {"https://acme.ae/": (503, HTML, b"")}
    with pytest.raises(CrawlError, match="Couldn't reach it"):
        await run("https://acme.ae/", make_fetcher(site))


async def test_failing_fetcher_on_start_raises_a_plain_error():
    async def boom(url, **_):
        raise OSError("down")

    with pytest.raises(CrawlError, match="Couldn't reach it"):
        await run("https://acme.ae/", boom)


# ---- fix round 1 ---------------------------------------------------------


def test_in_scope_file_like_start_covers_its_directory():
    s = "https://acme.ae/docs/intro.html"
    assert in_scope(s, "https://acme.ae/docs/other")
    assert in_scope(s, "https://acme.ae/docs/a/b")
    assert not in_scope(s, "https://acme.ae/blog")
    assert in_scope("https://acme.ae/intro.html", "https://acme.ae/anything")


async def test_safe_url_rejects_private_and_odd_targets():
    assert await safe_url("https://acme.ae/", public) is None
    assert await safe_url("http://127.0.0.1/", public) == "unsafe address"
    assert await safe_url("http://169.254.169.254/x", public) == "unsafe address"
    assert await safe_url("http://[::1]/", public) == "unsafe address"
    assert await safe_url("http://[fd00::1]/", public) == "unsafe address"
    assert await safe_url("http://[::ffff:10.0.0.1]/", public) == "unsafe address"
    assert await safe_url("ftp://acme.ae/", public) == "unsafe address"
    assert (
        await safe_url("https://acme.ae/", lambda h: ["93.184.216.34", "10.0.0.5"])
        == "unsafe address"
    )


async def test_start_url_on_a_private_address_is_refused():
    for url in ("http://127.0.0.1/", "ftp://acme.ae/", "http://169.254.169.254/"):
        with pytest.raises(CrawlError, match="That address can't be read"):
            await run(url, make_fetcher({}))


async def test_bad_port_is_a_plain_error():
    with pytest.raises(CrawlError, match="That address can't be read"):
        await run("https://acme.ae:99999/", make_fetcher({}))


def asked_for(request: httpx.Request) -> str:
    """The URL a pinned request stands for: its path on the name in the Host header."""
    return f"{request.url.scheme}://{request.headers['host']}{request.url.raw_path.decode()}"


def redirecting_transport(table):
    def handler(request):
        url = asked_for(request)
        if url in table:
            status, loc = table[url]
            if loc:
                return httpx.Response(status, headers={"location": loc})
            return httpx.Response(
                200, headers={"content-type": HTML}, content=page("ok")
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


async def test_fetcher_checks_every_redirect_hop():
    f = httpx_fetcher(
        resolver=public,
        transport=redirecting_transport(
            {
                "https://acme.ae/a": (302, "/b"),
                "https://acme.ae/b": (302, "http://169.254.169.254/latest"),
            }
        ),
    )
    result = await f("https://acme.ae/a")
    assert result.blocked == "unsafe address"


async def test_fetcher_follows_safe_redirects_and_caps_hops():
    table = {"https://acme.ae/a": (301, "/b"), "https://acme.ae/b": (200, None)}
    f = httpx_fetcher(resolver=public, transport=redirecting_transport(table))
    result = await f("https://acme.ae/a")
    assert result.status == 200 and result.final_url == "https://acme.ae/b"
    loop = {"https://acme.ae/a": (302, "/a")}
    f = httpx_fetcher(resolver=public, transport=redirecting_transport(loop))
    assert (await f("https://acme.ae/a")).blocked


async def test_unsafe_hop_beneath_start_is_skipped_and_on_start_is_an_error():
    transport = redirecting_transport(
        {
            "https://acme.ae/": (302, "http://169.254.169.254/"),
        }
    )
    with pytest.raises(CrawlError, match="That address can't be read"):
        await run(
            "https://acme.ae/", httpx_fetcher(resolver=public, transport=transport)
        )

    # Beneath the start, a hop to a private address is outside the link: never requested, not counted.
    def handler(request):
        if request.url.path == "/":
            return httpx.Response(
                200, headers={"content-type": HTML}, content=page('<a href="/go">g</a>')
            )
        if request.url.path == "/go":
            return httpx.Response(302, headers={"location": "http://10.0.0.1/"})
        return httpx.Response(404)

    seen = capturing_transport(handler)
    result = await run(
        "https://acme.ae/", httpx_fetcher(resolver=public, transport=seen)
    )
    assert result.skipped == []
    assert all(r.url.host != "10.0.0.1" for r in seen.seen)

    # An in-scope page whose host now resolves to a private address is skipped as unsafe.
    served = {"start": False}

    def rebinding(host):
        return ["10.0.0.1"] if served["start"] else ["93.184.216.34"]

    def start_then_next(request):
        if request.url.path == "/":
            served["start"] = True
            return httpx.Response(
                200,
                headers={"content-type": HTML},
                content=page('<a href="/next">n</a>'),
            )
        return httpx.Response(200, headers={"content-type": HTML}, content=page("x"))

    seen = capturing_transport(start_then_next)
    f = httpx_fetcher(resolver=rebinding, transport=seen)
    result = await run("https://acme.ae/", f)
    assert dict(result.skipped)["https://acme.ae/next"] == "unsafe address"
    assert all(r.url.host != "10.0.0.1" for r in seen.seen)


async def test_non_web_links_are_ignored_silently():
    site = {
        "https://acme.ae/": (
            200,
            HTML,
            page(
                '<a href="mailto:a@b.c">m</a><a href="tel:123">t</a>'
                '<a href="javascript:void(0)">j</a><a href="data:text/html,hi">d</a>'
            ),
        )
    }
    result = await run("https://acme.ae/", make_fetcher(site))
    assert result.skipped == []


async def test_slow_pages_time_out():
    async def fetch(url, **_):
        if url.endswith("/slow"):
            await asyncio.sleep(5)
        if url.endswith("/robots.txt"):
            return FetchResult(404, HTML, b"", url)
        body = page('<a href="/slow">s</a>') if url.endswith("acme.ae/") else page("x")
        return FetchResult(200, HTML, body, url)

    result = await run("https://acme.ae/", fetch, page_timeout=0.1)
    assert dict(result.skipped)["https://acme.ae/slow"] == "took too long"

    async def hang(url, **_):
        await asyncio.sleep(5)

    with pytest.raises(CrawlError, match="Couldn't reach it"):
        await run("https://acme.ae/", hang, page_timeout=0.1)


def test_title_inside_svg_is_ignored():
    html = "<html><head><title>Home</title></head><body><svg><title>icon</title></svg><p>x</p></body></html>"
    assert html_to_text(html) == ("Home", "x")


def test_unclosed_list_items_parse_quickly():
    html = "<ul>" + "<li>item" * 20000 + "</ul>"
    start = time.perf_counter()
    _, text = html_to_text(html)
    assert time.perf_counter() - start < 0.5
    assert text.count("item") == 20000


def test_skipped_element_with_stray_end_tags_does_not_leak():
    _, text = html_to_text("<nav><div>gone</nav>after</div><p>kept</p>")
    assert "gone" not in text and "kept" in text


async def test_trailing_slash_is_one_page():
    site = {
        "https://acme.ae/products": (200, HTML, page('<a href="/products/">self</a>')),
    }
    f = make_fetcher(site)
    result = await run("https://acme.ae/products/", f)
    assert len(result.pages) == 1
    assert f.calls.count("https://acme.ae/products") == 1


async def test_start_page_disallowed_by_robots_is_an_error():
    site = {
        "https://acme.ae/robots.txt": (
            200,
            "text/plain",
            b"User-agent: *\nDisallow: /\n",
        ),
        "https://acme.ae/": (200, HTML, page("hi")),
    }
    with pytest.raises(CrawlError):
        await run("https://acme.ae/", make_fetcher(site))


async def test_start_redirect_to_another_host_rebases_and_refetches_robots():
    site = {
        "https://acme.ae/": (200, HTML, page('<a href="/a">a</a><a href="/b">b</a>')),
        "https://www.acme.ae/robots.txt": (
            200,
            "text/plain",
            b"User-agent: *\nDisallow: /b\n",
        ),
        "https://www.acme.ae/a": (200, HTML, page("a")),
        "https://www.acme.ae/b": (200, HTML, page("b")),
    }
    f = make_fetcher(site, {"https://acme.ae/": "https://www.acme.ae/"})
    result = await run("https://acme.ae/", f)
    assert [p.url for p in result.pages] == [
        "https://www.acme.ae/",
        "https://www.acme.ae/a",
    ]
    assert dict(result.skipped)["https://www.acme.ae/b"] == "robots.txt"
    assert "https://www.acme.ae/robots.txt" in f.calls


async def test_progress_is_reported_after_skipped_pages_too():
    site = {
        "https://acme.ae/": (200, HTML, page('<a href="/a.pdf">a</a>')),
        "https://acme.ae/a.pdf": (200, "application/pdf", b"%PDF"),
    }
    seen = []
    await run(
        "https://acme.ae/",
        make_fetcher(site),
        on_progress=lambda r, d: seen.append((r, d)),
    )
    assert seen == [(1, 2), (1, 2)]


async def test_an_unresolvable_start_host_says_it_could_not_be_reached():
    def nowhere(host):
        raise OSError("no such host")

    with pytest.raises(CrawlError, match="Couldn't reach it"):
        await crawl("https://nowhere.example/", make_fetcher({}), resolver=nowhere)


# ---- final fix pass A ----------------------------------------------------


async def test_a_start_redirect_to_a_broader_root_keeps_the_original_path():
    site = {  # the fake serves a redirected page's body under the URL asked for
        "https://acme.ae/products": (
            200,
            HTML,
            page(
                '<a href="/products/x200">x</a><a href="/about">a</a>'
                '<a href="/careers">c</a><p>Home</p>'
            ),
        ),
        "https://www.acme.ae/products/x200": (200, HTML, page("X200")),
        "https://www.acme.ae/about": (200, HTML, page("About")),
        "https://www.acme.ae/careers": (200, HTML, page("Careers")),
    }
    f = make_fetcher(site, {"https://acme.ae/products": "https://www.acme.ae/"})
    result = await run("https://acme.ae/products", f)
    assert [p.url for p in result.pages] == [
        "https://www.acme.ae/",
        "https://www.acme.ae/products/x200",
    ]
    assert "https://www.acme.ae/about" not in f.calls
    assert "https://www.acme.ae/careers" not in f.calls


async def test_a_start_redirect_to_a_locale_path_reads_beneath_both_paths():
    site = {
        "https://acme.ae/products": (
            200,
            HTML,
            page(
                '<a href="/en/products/x200">x</a><a href="/products/y">y</a>'
                '<a href="/about">a</a>'
            ),
        ),
        "https://www.acme.ae/en/products/x200": (200, HTML, page("X200")),
        "https://www.acme.ae/products/y": (200, HTML, page("Y")),
        "https://www.acme.ae/about": (200, HTML, page("About")),
    }
    f = make_fetcher(
        site, {"https://acme.ae/products": "https://www.acme.ae/en/products"}
    )
    result = await run("https://acme.ae/products", f)
    assert [p.url for p in result.pages] == [
        "https://www.acme.ae/en/products",
        "https://www.acme.ae/en/products/x200",
        "https://www.acme.ae/products/y",
    ]
    assert "https://www.acme.ae/about" not in f.calls


async def test_a_same_host_start_redirect_reads_beneath_both_paths():
    site = {
        "https://acme.ae/products": (
            200,
            HTML,
            page(
                '<a href="/about/team">t</a><a href="/products/x200">x</a>'
                '<a href="/careers">c</a>'
            ),
        ),
        "https://acme.ae/about/team": (200, HTML, page("Team")),
        "https://acme.ae/products/x200": (200, HTML, page("X200")),
        "https://acme.ae/careers": (200, HTML, page("Careers")),
    }
    f = make_fetcher(site, {"https://acme.ae/products": "https://acme.ae/about"})
    result = await run("https://acme.ae/products", f)
    assert [p.url for p in result.pages] == [
        "https://acme.ae/about",
        "https://acme.ae/about/team",
        "https://acme.ae/products/x200",
    ]
    assert "https://acme.ae/careers" not in f.calls


async def test_a_root_that_redirects_to_a_home_page_still_reads_the_whole_site():
    site = {
        "https://acme.ae/": (
            200,
            HTML,
            page('<a href="/contact">c</a><a href="/products/x">x</a>'),
        ),
        "https://acme.ae/contact": (200, HTML, page("Contact")),
        "https://acme.ae/products/x": (200, HTML, page("X")),
    }
    f = make_fetcher(site, {"https://acme.ae/": "https://acme.ae/home"})
    result = await run("https://acme.ae/", f)
    assert [p.url for p in result.pages] == [
        "https://acme.ae/home",
        "https://acme.ae/contact",
        "https://acme.ae/products/x",
    ]


async def test_a_root_that_redirects_to_a_locale_still_reads_the_whole_site():
    site = {
        "https://acme.ae/": (
            200,
            HTML,
            page('<a href="/en/about">a</a><a href="/contact">c</a>'),
        ),
        "https://acme.ae/en/about": (200, HTML, page("About")),
        "https://acme.ae/contact": (200, HTML, page("Contact")),
    }
    f = make_fetcher(site, {"https://acme.ae/": "https://acme.ae/en"})
    result = await run("https://acme.ae/", f)
    assert [p.url for p in result.pages] == [
        "https://acme.ae/en",
        "https://acme.ae/en/about",
        "https://acme.ae/contact",
    ]


async def test_a_start_redirect_to_a_sub_page_keeps_its_siblings():
    site = {
        "https://acme.ae/products": (
            200,
            HTML,
            page(
                '<a href="/products/x200">x</a><a href="/products/overview/a">a</a>'
                '<a href="/about">b</a>'
            ),
        ),
        "https://acme.ae/products/x200": (200, HTML, page("X200")),
        "https://acme.ae/products/overview/a": (200, HTML, page("A")),
        "https://acme.ae/about": (200, HTML, page("About")),
    }
    f = make_fetcher(
        site, {"https://acme.ae/products": "https://acme.ae/products/overview"}
    )
    result = await run("https://acme.ae/products", f)
    assert [p.url for p in result.pages] == [
        "https://acme.ae/products/overview",
        "https://acme.ae/products/x200",
        "https://acme.ae/products/overview/a",
    ]
    assert "https://acme.ae/about" not in f.calls


async def test_a_same_host_start_redirect_still_honours_robots_txt():
    site = {
        "https://acme.ae/robots.txt": (
            200,
            "text/plain",
            b"User-agent: *\nDisallow: /private\n",
        ),
        "https://acme.ae/": (200, HTML, page("secret")),
    }
    f = make_fetcher(site, {"https://acme.ae/": "https://acme.ae/private"})
    with pytest.raises(CrawlError, match="That site asks not to be read"):
        await run("https://acme.ae/", f)


def capturing_transport(handler=None):
    """A MockTransport that records every request it is sent."""
    seen: list[httpx.Request] = []

    def handle(request):
        seen.append(request)
        if handler:
            return handler(request)
        return httpx.Response(200, headers={"content-type": HTML}, content=page("ok"))

    transport = httpx.MockTransport(handle)
    transport.seen = seen
    return transport


def rebinding_resolver():
    calls = []

    def resolve(host):
        calls.append(host)
        return ["93.184.216.34"] if len(calls) == 1 else ["127.0.0.1"]

    return resolve


async def test_the_fetcher_connects_to_the_address_it_checked():
    transport = capturing_transport()
    f = httpx_fetcher(resolver=rebinding_resolver(), transport=transport)
    result = await f("http://acme.ae/a?x=1")
    (sent,) = transport.seen
    assert sent.url.host == "93.184.216.34" and sent.url.raw_path == b"/a?x=1"
    assert sent.headers["host"] == "acme.ae"
    assert result.status == 200 and result.final_url == "http://acme.ae/a?x=1"


async def test_https_is_pinned_with_the_name_for_tls_and_the_port_kept():
    transport = capturing_transport()
    f = httpx_fetcher(resolver=public, transport=transport)
    await f("https://acme.ae/")
    await f("https://acme.ae:8443/x")
    first, second = transport.seen
    assert str(first.url) == "https://93.184.216.34/"
    assert first.extensions["sni_hostname"] == "acme.ae"
    assert first.headers["host"] == "acme.ae"
    assert str(second.url) == "https://93.184.216.34:8443/x"
    assert second.headers["host"] == "acme.ae:8443"
    assert second.extensions["sni_hostname"] == "acme.ae"


async def test_ipv6_and_literal_addresses_are_requested_as_checked():
    transport = capturing_transport()
    f = httpx_fetcher(resolver=lambda h: ["2606:2800:220:1::248"], transport=transport)
    await f("http://acme.ae/v6")

    def no_dns(host):
        raise AssertionError("a literal address needs no lookup")

    await httpx_fetcher(resolver=no_dns, transport=transport)(
        "http://93.184.216.34/lit"
    )
    v6, literal = transport.seen
    assert str(v6.url) == "http://[2606:2800:220:1::248]/v6"
    assert v6.headers["host"] == "acme.ae"
    assert str(literal.url) == "http://93.184.216.34/lit"


async def test_every_redirect_hop_is_resolved_checked_and_pinned():
    addresses = {
        "acme.ae": ["93.184.216.34"],
        "www.acme.ae": ["93.184.216.35"],
        "evil.example": ["10.0.0.7"],
    }

    def handler(request):
        asked = (request.headers["host"], request.url.path)
        moves = {
            ("acme.ae", "/a"): "https://www.acme.ae/b",
            ("acme.ae", "/r"): "/b2",
            ("acme.ae", "/c"): "http://evil.example/",
        }
        if asked in moves:
            return httpx.Response(302, headers={"location": moves[asked]})
        return httpx.Response(200, headers={"content-type": HTML}, content=page("ok"))

    transport = capturing_transport(handler)
    f = httpx_fetcher(resolver=lambda h: addresses[h], transport=transport)

    moved = await f("https://acme.ae/a")
    assert moved.final_url == "https://www.acme.ae/b"
    hop = transport.seen[-1]
    assert str(hop.url) == "https://93.184.216.35/b"
    assert hop.headers["host"] == "www.acme.ae"
    assert hop.extensions["sni_hostname"] == "www.acme.ae"

    relative = await f("https://acme.ae/r")
    assert relative.final_url == "https://acme.ae/b2"
    assert str(transport.seen[-1].url) == "https://93.184.216.34/b2"

    before = len(transport.seen)
    blocked = await f("https://acme.ae/c")
    assert blocked.blocked == "unsafe address"
    assert len(transport.seen) == before + 1  # the private hop is never requested
    assert all(r.headers["host"] != "evil.example" for r in transport.seen)


async def test_the_next_checked_address_is_tried_when_one_will_not_connect():
    def handler(request):
        if request.url.host == "93.184.216.34":
            raise httpx.ConnectError("no route", request=request)
        return httpx.Response(200, headers={"content-type": HTML}, content=page("ok"))

    transport = capturing_transport(handler)
    f = httpx_fetcher(
        resolver=lambda h: ["93.184.216.34", "93.184.216.35"], transport=transport
    )
    result = await f("https://acme.ae/")
    assert result.status == 200
    assert [r.url.host for r in transport.seen] == ["93.184.216.34", "93.184.216.35"]


async def test_the_fetcher_ignores_environment_proxies(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    made = []

    class Recording(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(httpx, "AsyncClient", Recording)
    f = httpx_fetcher(resolver=public, transport=capturing_transport())
    await f("https://acme.ae/")
    assert made and all(client.trust_env is False for client in made)


async def test_an_off_scope_redirect_target_is_never_requested():
    def handler(request):
        url = asked_for(request)
        if url == "https://acme.ae/products":
            return httpx.Response(
                200,
                headers={"content-type": HTML},
                content=page('<a href="/products/go">g</a>'),
            )
        if url == "https://acme.ae/products/go":
            return httpx.Response(302, headers={"location": "https://other.com/x"})
        return httpx.Response(404)

    transport = capturing_transport(handler)
    f = httpx_fetcher(resolver=public, transport=transport)
    result = await run("https://acme.ae/products", f)
    assert [p.url for p in result.pages] == ["https://acme.ae/products"]
    assert result.skipped == []
    assert all(r.headers["host"] != "other.com" for r in transport.seen)


class Untouchable(httpx.AsyncByteStream):
    """A body that fails the test if anyone reads it."""

    async def __aiter__(self):
        raise AssertionError("the body was read")
        yield b""  # pragma: no cover


async def test_a_pdf_or_other_non_web_response_body_is_not_read():
    def handler(request):
        if request.url.path == "/guide.pdf":
            ctype = "application/pdf"
        else:
            ctype = "image/png"
        return httpx.Response(
            200, headers={"content-type": ctype}, stream=Untouchable()
        )

    f = httpx_fetcher(resolver=public, transport=httpx.MockTransport(handler))
    pdf = await f("https://acme.ae/guide.pdf")
    assert (
        pdf.status == 200 and pdf.content_type == "application/pdf" and pdf.body == b""
    )
    image = await f("https://acme.ae/logo")
    assert image.content_type == "image/png" and image.body == b""


async def test_robots_txt_is_still_read_through_the_real_fetcher():
    def handler(request):
        path = request.url.path
        if path == "/robots.txt":
            return httpx.Response(
                200,
                headers={"content-type": "application/octet-stream"},
                content=b"User-agent: *\nDisallow: /products/private\n",
            )
        if path == "/products":
            return httpx.Response(
                200,
                headers={"content-type": HTML},
                content=page('<a href="/products/private">p</a>'),
            )
        return httpx.Response(200, headers={"content-type": HTML}, content=page("x"))

    transport = capturing_transport(handler)
    f = httpx_fetcher(resolver=public, transport=transport)
    result = await run("https://acme.ae/products", f)
    assert dict(result.skipped)["https://acme.ae/products/private"] == "robots.txt"
    assert all(r.url.path != "/products/private" for r in transport.seen)


async def test_fetches_are_capped_at_three_times_the_page_cap():
    links = "".join(f'<a href="/f{i}.pdf">f</a>' for i in range(100))
    site = {"https://acme.ae/": (200, HTML, page(links))}
    for i in range(100):
        site[f"https://acme.ae/f{i}.pdf"] = (200, "application/pdf", b"")
    f = make_fetcher(site)
    result = await run("https://acme.ae/", f, max_pages=5)
    assert len(f.calls) == 15  # robots.txt included
    assert len(result.pages) == 1 and len(result.skipped) == 13


async def test_pages_are_parsed_off_the_event_loop(monkeypatch):
    import threading

    from backend.services.knowledge import crawl as crawl_module

    loop_thread = threading.get_ident()
    threads = []
    real = crawl_module._parse

    def watching(html):
        threads.append(threading.get_ident())
        return real(html)

    monkeypatch.setattr(crawl_module, "_parse", watching)
    site = {"https://acme.ae/": (200, HTML, page("hello"))}
    result = await run("https://acme.ae/", make_fetcher(site))
    assert result.pages[0].text == "hello"
    assert threads and loop_thread not in threads


# ---- contact details (issue #29) --------------------------------------------


def page_text(body: str) -> str:
    return page(body).decode()


def cf(email: str, key: int = 0x5A) -> str:
    """An address as Cloudflare's email protection hides it."""
    return f"{key:02x}" + "".join(f"{b ^ key:02x}" for b in email.encode())


def test_mailto_links_keep_their_address():
    _, text = html_to_text(page_text(
        '<p>Send your CV: <a href="mailto:hr@acme.example?subject=CV">Email us</a></p>'
        '<p>Write to <a href="mailto:info@acme.example">info@acme.example</a></p>'
        '<p><a href="mailto:Sales%40acme.example"></a></p>'))
    assert "Send your CV: Email us (hr@acme.example)" in text
    assert "Write to info@acme.example" in text and "(info@acme.example)" not in text  # said once
    assert "Sales@acme.example" in text


def test_tel_links_keep_their_number():
    _, text = html_to_text(page_text(
        '<p><a href="tel:+97145550000">Call our recruitment team</a></p>'
        '<p>Phone: <a href="tel:+971-4-555-0001">+971 4 555 0001</a></p>'))
    assert "Call our recruitment team (+97145550000)" in text
    assert "Phone: +971 4 555 0001" in text and "(+971-4-555-0001)" not in text


def test_footer_contact_lines_are_kept_and_the_rest_of_the_furniture_is_not():
    _, text = html_to_text(page_text(
        "<header><a href='/'>Home</a><a href='/jobs'>Jobs</a></header>"
        "<main><h1>Careers</h1><p>Join our team.</p></main>"
        "<footer><p>Quick links</p><p>Privacy policy</p><p>&copy; 2010-2024 Acme</p>"
        "<p>Careers: careers@acme.example</p><p>Tel: +971 4 555 0000</p>"
        "<address>Office 12, Tower B, Sheikh Zayed Road, Dubai</address>"
        "<p><a href='mailto:hr@acme.example'>Email HR</a></p></footer>"))
    assert text.split("\n") == [
        "Careers", "Join our team.", "Contact details:", "Careers: careers@acme.example", "Tel: +971 4 555 0000",
        "Office 12, Tower B, Sheikh Zayed Road, Dubai", "Email HR (hr@acme.example)"]


def test_aside_and_header_contacts_are_kept_but_scripts_and_hidden_parts_stay_dropped():
    _, text = html_to_text(page_text(
        "<header><p>Call +971 4 555 0000</p></header><aside><p>jobs@acme.example</p></aside>"
        "<p>Body</p><script>var e = 'leak@acme.example';</script>"
        "<div aria-hidden='true'>hidden@acme.example</div><div class='cookie'>cookie@acme.example</div>"))
    assert "Call +971 4 555 0000" in text and "jobs@acme.example" in text
    assert "leak@" not in text and "hidden@" not in text and "cookie@" not in text


def test_a_contact_line_already_on_the_page_is_not_repeated():
    _, text = html_to_text(page_text("<p>Email hr@acme.example</p><footer><p>Email hr@acme.example</p></footer>"))
    assert text == "Email hr@acme.example"


def test_cloudflare_protected_emails_are_decoded():
    from backend.services.knowledge.crawl import decode_cfemail

    assert decode_cfemail(cf("careers@acme.example")) == "careers@acme.example"
    assert decode_cfemail(cf("hr@acme.example", 0x17)) == "hr@acme.example"
    assert decode_cfemail("zz") is None and decode_cfemail("") is None and decode_cfemail(cf("not an email")) is None
    _, text = html_to_text(page_text(
        f'<p>Recruitment: <span class="__cf_email__" data-cfemail="{cf("careers@acme.example")}">[email&#160;protected]</span></p>'
        f'<p><a href="/cdn-cgi/l/email-protection#{cf("hr@acme.example")}">Email HR</a></p>'
        f'<p><a href="/cdn-cgi/l/email-protection#{cf("jobs@acme.example")}"><span class="__cf_email__" '
        f'data-cfemail="{cf("jobs@acme.example")}">[email&#160;protected]</span></a></p>'
        f'<footer><a href="/cdn-cgi/l/email-protection" class="__cf_email__" data-cfemail="{cf("info@acme.example")}">'
        "[email&#160;protected]</a></footer>"))
    assert "Recruitment: careers@acme.example" in text
    assert "Email HR (hr@acme.example)" in text
    assert "\njobs@acme.example\n" in text and text.count("jobs@acme.example") == 1
    assert "info@acme.example" in text
    assert "protected" not in text


async def test_cloudflare_email_links_are_not_followed():
    site = {"https://acme.ae/": (200, HTML, page(f'<a href="/cdn-cgi/l/email-protection#{cf("a@acme.ae")}">mail</a>'))}
    f = make_fetcher(site)
    result = await run("https://acme.ae/", f)
    assert [c for c in f.calls if "cdn-cgi" in c] == [] and result.skipped == []
    assert "mail (a@acme.ae)" in result.pages[0].text


async def test_the_sites_footer_contacts_are_kept_once_per_link():
    footer = "<footer><p>Careers: careers@acme.ae</p><p>Terms</p></footer>"
    site = {
        "https://acme.ae/": (200, HTML, page(f'<p>Home</p><a href="/jobs">jobs</a>{footer}')),
        "https://acme.ae/jobs": (200, HTML, page(f"<p>Open roles</p>{footer}")),
    }
    result = await run("https://acme.ae/", make_fetcher(site))
    texts = {p.url: p.text for p in result.pages}
    assert texts["https://acme.ae/"].endswith("Contact details:\nCareers: careers@acme.ae")
    assert texts["https://acme.ae/jobs"] == "Open roles"


async def test_a_page_built_by_javascript_is_flagged():
    from backend.services.knowledge.crawl import LITTLE_TEXT

    app = page('<div id="root"></div><noscript>You need to enable JavaScript to run this app.</noscript>'
               '<script src="/static/main.js"></script>')
    words = " ".join(["word"] * 60)
    site = {
        "https://acme.ae/": (200, HTML, page(f'<p>Welcome</p><a href="/app">a</a><a href="/plain">p</a>'
                                             f'<a href="/long">l</a>')),
        "https://acme.ae/app": (200, HTML, app),
        "https://acme.ae/plain": (200, HTML, page("<p>Short and static.</p>")),
        "https://acme.ae/long": (200, HTML, page(f"<p>{words}</p>" + "<script>x()</script>" * 5)),
    }
    result = await run("https://acme.ae/", make_fetcher(site))
    warnings = {p.url: p.warning for p in result.pages}
    assert warnings == {"https://acme.ae/": None, "https://acme.ae/app": LITTLE_TEXT,
                        "https://acme.ae/plain": None, "https://acme.ae/long": None}
    assert LITTLE_TEXT == "Little text found: this page may be built with JavaScript, which Keevah can't run"
