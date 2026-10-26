import asyncio
from datetime import datetime, timedelta

import httpx2
import pytest

from recommendations.collection_models import ArticleReference, FetchState
from recommendations.incremental import IncrementalCollector
from recommendations.news import FEEDS
from recommendations.pipeline import PipelineReport, PipelineSettings, prepare_cycle
from recommendations.semantic import SemanticSearch
from recommendations.tests.conftest import NOW, article
from recommendations.tests.test_article_service import ArticleMemoryRepository, TopicEncoder

URL = "https://www.cbr.ru/press/one"
RSS = f"<rss><channel><item><link>{URL}</link><pubDate>Thu, 22 Oct 2026 00:00:00 +0000</pubDate></item></channel></rss>"
HTML = '<h1>Кредитные ставки</h1><div class="text_block">Кредитные ставки для бизнеса сохранятся.</div>'


class CollectionMemory(ArticleMemoryRepository):
    def __init__(self) -> None:
        super().__init__()
        self.states: dict[str, FetchState] = {}

    def get_fetch_state(self, url: str) -> FetchState | None:
        return self.states.get(url)

    def save_fetch_state(self, state: FetchState) -> None:
        self.states[state.url] = state

    def latest_article_reference(self, url: str) -> ArticleReference | None:
        items = [item for item in self.articles.values() if item.source.url == url]
        if not items:
            return None
        source = max(items, key=lambda item: item.source.fetched_at or NOW).source
        return ArticleReference(
            source_id=source.source_id,
            published_at=source.published_at,
            fetched_at=source.fetched_at,
        )

    def due_article_states(self, now: datetime, limit: int) -> tuple[FetchState, ...]:
        return tuple(
            s
            for s in self.states.values()
            if s.kind == "article" and s.next_check_at <= now and (s.source_id or s.error_code)
        )[:limit]


def test_retail_revalidates_known_article_after_it_disappears_from_rss() -> None:
    repo = CollectionMemory()
    encoder = TopicEncoder()
    search = SemanticSearch(encoder, repo)
    stage = 0
    requested: list[str] = []
    url = "https://www.retail.ru/news/one/"

    def handler(request: httpx2.Request) -> httpx2.Response:
        requested.append(str(request.url))
        if str(request.url) == FEEDS["retail"]:
            feed = (
                '<rss xmlns="http://backend.userland.com/rss2"><channel>'
                + (
                    f"<item><link>{url}</link><pubDate>Thu, 22 Oct 2026 00:00:00 +0000</pubDate></item>"
                    if stage == 0
                    else ""
                )
                + "</channel></rss>"
            )
            return httpx2.Response(200, text=feed)
        return httpx2.Response(
            200,
            text='<h1>Тарифы</h1><div class="contain__description-material">Кредитные ставки для бизнеса.</div>',
        )

    async def cycle(when: datetime) -> PipelineReport:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            collector = IncrementalCollector(client, repo, listing_pages=0, now=when)
            return await prepare_cycle(
                repo, search, PipelineSettings(sources=("retail",)), collector
            )

    assert asyncio.run(cycle(NOW)).prepared == 1
    count = len(encoder.calls)
    stage = 1
    repeat = asyncio.run(cycle(NOW + timedelta(hours=7)))
    assert requested.count(url) == 2
    assert repeat.inserted == repeat.prepared == 0
    assert len(repo.cards) == 1 and len(encoder.calls) == count


def test_incremental_restart_skips_known_pages_revalidates_and_prepares_changed_version() -> None:
    repo = CollectionMemory()
    encoder = TopicEncoder()
    search = SemanticSearch(encoder, repo)
    stage = 0
    requests: list[httpx2.Request] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        if str(request.url) == FEEDS["cbr"]:
            if stage:
                assert request.headers["If-None-Match"] == '"feed-v1"'
                return httpx2.Response(304)
            return httpx2.Response(200, text=RSS, headers={"ETag": '"feed-v1"'})
        if stage == 2:
            assert request.headers["If-None-Match"] == '"article-v1"'
            return httpx2.Response(304)
        return httpx2.Response(
            200,
            text=HTML.replace("сохранятся", "изменятся") if stage == 3 else HTML,
            headers={"ETag": f'"article-v{2 if stage == 3 else 1}"'},
        )

    async def cycle(when: datetime) -> PipelineReport:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            collector = IncrementalCollector(client, repo, listing_pages=0, now=when)
            return await prepare_cycle(repo, search, PipelineSettings(sources=("cbr",)), collector)

    first = asyncio.run(cycle(NOW))
    assert first.inserted == first.prepared == 1 and first.http_requests == 2
    count = len(encoder.calls)
    stage = 1
    second = asyncio.run(cycle(NOW + timedelta(minutes=5)))
    assert second.http_requests == 1 and second.article_requests == 0
    assert second.skipped_recent == 1 and second.not_modified == 1
    assert second.prepared == second.inserted == 0 and len(encoder.calls) == count
    stage = 2
    third = asyncio.run(cycle(NOW + timedelta(hours=6)))
    assert third.article_requests == 1 and third.not_modified == 2 and third.prepared == 0
    stage = 3
    fourth = asyncio.run(cycle(NOW + timedelta(hours=12)))
    # A change inside articleBody must create a new immutable version.
    assert fourth.article_requests == 1 and fourth.llm_calls == 0
    assert fourth.inserted == fourth.prepared == 1 and len(repo.articles) == 2
    assert all(r.url.host == "www.cbr.ru" for r in requests)


def test_existing_corpus_bootstraps_without_article_download_or_duplicates() -> None:
    repo = CollectionMemory()
    repo.save_article(article("Кредитные ставки для бизнеса.", url=URL))

    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == FEEDS["cbr"]
        return httpx2.Response(200, text=RSS)

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            collector = IncrementalCollector(client, repo, listing_pages=0, now=NOW)
            items, errors = await collector.collect(("cbr",), 10)
        assert not items and not errors and collector.stats.article_requests == 0
        assert repo.states[URL].source_id and collector.stats.skipped_recent == 1

    asyncio.run(scenario())


def test_fetch_metadata_is_not_committed_before_article_storage() -> None:
    repo = CollectionMemory()

    async def scenario() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(
                lambda req: httpx2.Response(200, text=RSS if "rss" in req.url.path else HTML)
            )
        ) as client:
            collector = IncrementalCollector(client, repo, listing_pages=0, now=NOW)
            items, errors = await collector.collect(("cbr",), 10)
            assert len(items) == 1 and not errors
            assert URL not in repo.states
            repo.insert_article(items[0])
            await collector.acknowledge(items[0])
            assert repo.states[URL].source_id == items[0].source.source_id

    asyncio.run(scenario())


def test_source_retry_after_stops_requests_and_survives_restart() -> None:
    repo = CollectionMemory()
    calls = 0

    def handler(_: httpx2.Request) -> httpx2.Response:
        nonlocal calls
        calls += 1
        return httpx2.Response(429, headers={"Retry-After": "900"})

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            one = IncrementalCollector(client, repo, now=NOW)
            assert (await one.collect(("interfax",), 10))[1]
            two = IncrementalCollector(client, repo, now=NOW + timedelta(minutes=5))
            assert (await two.collect(("interfax",), 10))[1] == ("interfax: source_backoff",)
        assert calls == 1
        assert repo.states[FEEDS["interfax"]].next_check_at == NOW + timedelta(minutes=15)

    asyncio.run(scenario())


def test_network_outage_stops_the_source_instead_of_timing_out_every_article() -> None:
    calls: list[str] = []
    repo = CollectionMemory()

    def handler(request: httpx2.Request) -> httpx2.Response:
        calls.append(str(request.url))
        if str(request.url) == FEEDS["cbr"]:
            return httpx2.Response(
                200,
                text=RSS.replace(
                    "</channel>", "<item><link>https://www.cbr.ru/press/two</link></item></channel>"
                ),
            )
        raise httpx2.ConnectTimeout("unit timeout")

    async def scenario() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            items, errors = await IncrementalCollector(client, repo, now=NOW).collect(("cbr",), 20)
        assert not items and errors == ("cbr: source_transport_error",)
        assert len(calls) == 2 and repo.states[FEEDS["cbr"]].error_code == "ConnectTimeout"

    asyncio.run(scenario())


def test_due_article_is_rechecked_after_disappearing_from_rss() -> None:
    repo = CollectionMemory()
    item = article("Кредитные ставки для бизнеса.", url=URL)
    repo.save_article(item)
    repo.states[URL] = FetchState(
        url=URL,
        kind="article",
        checked_at=NOW - timedelta(hours=6),
        next_check_at=NOW,
        source_id=item.source.source_id,
        published_at=NOW,
    )

    async def scenario() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(
                lambda req: httpx2.Response(
                    200, text="<rss><channel/></rss>" if "rss" in req.url.path else HTML
                )
            )
        ) as client:
            collector = IncrementalCollector(client, repo, listing_pages=0, now=NOW)
            items, errors = await collector.collect(("cbr",), 10)
        assert len(items) == 1 and not errors and collector.stats.article_requests == 1

    asyncio.run(scenario())


def test_failed_new_url_retries_even_after_disappearing_from_rss() -> None:
    repo = CollectionMemory()
    second_cycle = False

    def handler(request: httpx2.Request) -> httpx2.Response:
        if str(request.url) == FEEDS["cbr"]:
            return httpx2.Response(200, text="<rss><channel/></rss>" if second_cycle else RSS)
        return httpx2.Response(200, text=HTML) if second_cycle else httpx2.Response(500)

    async def cycle(when: datetime) -> tuple[int, tuple[str, ...]]:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            items, errors = await IncrementalCollector(client, repo, now=when).collect(("cbr",), 10)
        return len(items), errors

    assert asyncio.run(cycle(NOW))[0] == 0
    assert repo.states[URL].error_code and repo.states[URL].source_id is None
    second_cycle = True
    count, errors = asyncio.run(cycle(NOW + timedelta(minutes=5)))
    assert count == 1 and not errors


def test_conditional_redirect_rejects_foreign_hosts_and_unconditional_304() -> None:
    async def scenario() -> None:
        for response in (
            httpx2.Response(302, headers={"Location": "https://evil.example"}),
            httpx2.Response(304),
        ):
            async with httpx2.AsyncClient(
                transport=httpx2.MockTransport(lambda _, value=response: value)
            ) as client:
                with pytest.raises(ValueError):
                    await IncrementalCollector(
                        client, CollectionMemory(), now=NOW
                    ).fetch_conditional(URL)

    asyncio.run(scenario())


def test_retail_parser_upgrade_fetches_full_body_once_and_preserves_old_article() -> None:
    from recommendations.collection_models import FeedEntry
    from recommendations.news import RETAIL_PARSER_VERSION

    repo = CollectionMemory()
    url = "https://www.retail.ru/news/reparse/"
    old = article("Основной текст. Чужая новость про рестораны.", url=url)
    repo.save_article(old)
    repo.save_fetch_state(
        FetchState(
            url=url,
            kind="article",
            checked_at=NOW,
            next_check_at=NOW + timedelta(hours=6),
            source_id=old.source.source_id,
            published_at=NOW,
            etag='"old"',
        )
    )
    requests = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        assert "if-none-match" not in request.headers
        return httpx2.Response(
            200,
            text='<h1>Заголовок</h1><div class="contain__description-material"><p>Основной текст.</p><h4><a href="/news/other/">Чужая новость про рестораны</a></h4></div>',
            headers={"etag": '"new"'},
        )

    async def run() -> None:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            collector = IncrementalCollector(client, repo, now=NOW + timedelta(minutes=5))
            updated = await collector._article(FeedEntry(url=url, published_at=NOW))
            assert updated is not None and updated.source.source_id != old.source.source_id
            assert "Чужая новость" not in updated.source.text
            # Parser metadata is acknowledged only after durable storage.
            assert repo.get_fetch_state(url).parser_version is None  # type: ignore[union-attr]
            repo.save_article(updated)
            await collector.acknowledge(updated)
            assert repo.get_fetch_state(url).parser_version == RETAIL_PARSER_VERSION  # type: ignore[union-attr]
            assert await collector._article(FeedEntry(url=url, published_at=NOW)) is None

    asyncio.run(run())
    assert len(requests) == 1 and len(repo.articles) == 2
