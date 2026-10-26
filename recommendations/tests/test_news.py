import asyncio

import httpx2
import pytest

from recommendations.news import NewsCollector, canonical_url, parse_article, parse_feed
from recommendations.tests.conftest import NOW


def test_feed_dates_tracking_and_foreign_urls() -> None:
    rss = b"""<rss><channel><item><link>https://www.cbr.ru/press/a?utm_source=x&amp;id=1#anchor</link>
    <pubDate>Wed, 21 Oct 2026 12:00:00 +0300</pubDate></item>
    <item><link>https://evil.example/page</link></item></channel></rss>"""
    result = parse_feed(rss)
    assert len(result) == 1
    assert result[0][0] == "https://www.cbr.ru/press/a?id=1"
    assert result[0][1] is not None and result[0][1].hour == 9


def test_namespaced_retail_feed_and_article_exclude_sidebar() -> None:
    rss = b'<rss xmlns="http://backend.userland.com/rss2"><channel><item><link>https://www.retail.ru/news/unit/?utm_source=x</link><pubDate>Sun, 25 Oct 2026 10:00:00 +0300</pubDate></item></channel></rss>'
    entries = parse_feed(rss)
    assert entries[0][0] == "https://www.retail.ru/news/unit/"
    html = '<h1>Изменение правил</h1><div class="news__aside">OTHER NEWS</div><div class="contain__description-material"><p>Основной текст.</p><script>AD()</script></div>'
    source = parse_article(html, entries[0][0], entries[0][1], NOW).source
    assert source.text == "Изменение правил\nОсновной текст."
    assert source.published_at is not None and source.published_at.hour == 7


def test_retail_discovery_does_not_ingest_company_pr_or_cross_publisher_links() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.startswith("/rss/"):
            return httpx2.Response(
                200,
                text="<rss><channel><item><link>https://www.retail.ru/news/one/</link></item><item><link>https://www.retail.ru/rbc/advert/</link></item><item><link>https://www.interfax.ru/business/other</link></item></channel></rss>",
            )
        assert request.url.path == "/news/one/"
        return httpx2.Response(
            200,
            text='<h1>Новость</h1><div class="contain__description-material">Полный текст</div>',
        )

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            items, errors = await NewsCollector(client).collect(("retail",), 10)
        assert len(items) == 1 and not errors

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "value",
    [
        "http://www.cbr.ru/",
        "https://www.cbr.ru.evil.example/",
        "https://user:pass@www.cbr.ru/",
        "https://www.cbr.ru:9999/",
    ],
)
def test_only_configured_https_publishers_are_fetchable(value: str) -> None:
    with pytest.raises(ValueError):
        canonical_url(value)


def test_unsafe_feed_is_rejected() -> None:
    with pytest.raises(ValueError, match="unsafe"):
        parse_feed(b'<!DOCTYPE rss [<!ENTITY x "text">]><rss/>')


@pytest.mark.parametrize("selector", ["text_block", "landing-text", "textMTitle"])
def test_html_excludes_navigation_and_preserves_header_modality(selector: str) -> None:
    url = (
        "https://www.cbr.ru/press/a"
        if selector != "textMTitle"
        else "https://www.interfax.ru/business/a"
    )
    html = f'<nav>unrelated</nav><h1>Банк прогнозирует изменение</h1><div class="{selector}"><p>Факт новости.</p><script>ignore()</script></div>'
    item = parse_article(html, url, None, NOW)
    assert item.source.text == "Банк прогнозирует изменение\nФакт новости."
    assert item.source.published_at is None
    assert item.source.fetched_at == NOW
    assert item == parse_article(html, url, None, NOW)


def test_partial_feed_failure_preserves_success_and_redirect_is_checked() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if "interfax" in str(request.url):
            return httpx2.Response(503)
        if "/rss/" in str(request.url):
            return httpx2.Response(
                200,
                content=b"<rss><channel><item><link>https://www.cbr.ru/press/a</link></item></channel></rss>",
            )
        return httpx2.Response(200, text='<h1>Unit</h1><div class="text_block">Unit body</div>')

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            articles, errors = await NewsCollector(client).collect(("cbr", "interfax"), 10)
            assert len(articles) == 1 and errors == ("interfax: feed_unavailable",)
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(
                lambda _: httpx2.Response(302, headers={"location": "https://evil.example"})
            )
        ) as client:
            with pytest.raises(ValueError):
                await NewsCollector(client).fetch("https://www.cbr.ru/")

    asyncio.run(scenario())


def test_empty_business_rss_falls_back_to_listing_and_page_metadata() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/rss.asp":
            return httpx2.Response(200, content=b"<rss><channel/></rss>")
        if request.url.path == "/business/":
            return httpx2.Response(
                200, text='<a href="/business/123">Unit</a><a href="/sport/12">Sport</a>'
            )
        return httpx2.Response(
            200,
            text='<meta itemprop="datePublished" content="2026-10-21T19:00:00+03:00"><h1>Unit</h1><div class="textMTitle">Unit body</div>',
        )

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            articles, errors = await NewsCollector(client).collect(("interfax",), 2)
            assert len(articles) == 1 and not errors
            assert articles[0].source.published_at is not None

    asyncio.run(scenario())


def test_interfax_collection_selects_business_articles() -> None:
    requested: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requested.append(str(request.url))
        if request.url.path == "/rss.asp":
            return httpx2.Response(
                200,
                content=b"<rss><channel><item><link>https://www.interfax.ru/sport/1</link></item><item><link>https://www.interfax.ru/business/2</link></item></channel></rss>",
            )
        return httpx2.Response(200, text='<h1>Unit</h1><div class="textMTitle">Business news</div>')

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            articles, errors = await NewsCollector(client).collect(("interfax",), 2)
            assert len(articles) == 1 and not errors
            assert all("/sport/" not in url for url in requested)

    asyncio.run(scenario())


def test_bounded_business_pagination_supplements_rss_without_duplicate_fetches() -> None:
    requested: list[str] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        requested.append(path)
        if path == "/rss.asp":
            return httpx2.Response(
                200,
                text="<rss><channel><item><link>https://www.interfax.ru/business/1</link></item></channel></rss>",
            )
        if path == "/business/":
            return httpx2.Response(
                200, text='<a href="/business/1">One</a><time datetime="2026-10-22T12:00"></time>'
            )
        if path == "/business/timeline/2026-10-22T12:00":
            return httpx2.Response(
                200, text='<a href="/business/2">Two</a><time datetime="2026-10-21T12:00"></time>'
            )
        return httpx2.Response(
            200, text='<h1>Article</h1><div class="textMTitle">Unique body ' + path + "</div>"
        )

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            items, errors = await NewsCollector(client, listing_pages=2).collect(("interfax",), 10)
        assert len(items) == 2 and not errors
        assert requested.count("/business/1") == 1
        assert "/business/timeline/2026-10-21T12:00" not in requested

    asyncio.run(scenario())


def test_listing_failure_keeps_available_rss_articles() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/rss.asp":
            return httpx2.Response(
                200,
                text="<rss><channel><item><link>https://www.interfax.ru/business/1</link></item></channel></rss>",
            )
        if request.url.path == "/business/":
            return httpx2.Response(503)
        return httpx2.Response(
            200, text='<h1>Article</h1><div class="textMTitle">Available RSS article</div>'
        )

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            items, errors = await NewsCollector(client, listing_pages=2).collect(("interfax",), 10)
        assert len(items) == 1 and errors == ("interfax: business_listing_unavailable",)

    asyncio.run(scenario())


def test_retail_inline_related_headings_are_not_event_facts_but_prose_links_survive() -> None:
    html = """<h1>Продажи сети</h1><div class="contain__description-material">
    <p>Основной текст о спросе.</p><h5><p>Photo/Shutterstock/Fotodom</p></h5>
    <h4>Настоящий подзаголовок</h4><p>Ссылка на <a href="/news/report/">исследование</a> в основном тексте.</p>
    <h4><p><a href="https://www.retail.ru/cases/delivery/">Доставка готовой еды соседней компании</a></p></h4>
    <h4><p><a href="/news/another/">Налоги для ресторанов: другой материал</a></p></h4></div>"""
    source = parse_article(html, "https://www.retail.ru/news/main/", NOW, NOW).source
    assert "Основной текст" in source.text and "Настоящий подзаголовок" in source.text
    assert "исследование" in source.text
    assert "Доставка готовой еды" not in source.text and "Налоги для ресторанов" not in source.text
    assert "Shutterstock" not in source.text
