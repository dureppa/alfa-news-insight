"""Incremental RSS discovery and bounded conditional revalidation. No model calls."""

import asyncio
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import httpx2

from recommendations.collection_models import (
    CollectionStats,
    CollectionStore,
    FeedEntry,
    FetchKind,
    FetchResponse,
    FetchState,
)
from recommendations.models import Article
from recommendations.news import (
    FEEDS,
    MAX_BYTES,
    RETAIL_PARSER_VERSION,
    NewsCollector,
    canonical_url,
    parse_article,
    parse_feed,
)
from recommendations.publishers import publisher_entry


class SourceCooldownError(RuntimeError):
    def __init__(self, seconds: int) -> None:
        self.seconds = seconds
        super().__init__("source_cooldown")


class IncrementalCollector(NewsCollector):
    def __init__(
        self,
        client: httpx2.AsyncClient,
        repository: CollectionStore,
        *,
        listing_pages: int = 3,
        interval_seconds: int = 300,
        article_refresh_seconds: int = 21600,
        listing_refresh_seconds: int = 3600,
        now: datetime | None = None,
    ) -> None:
        super().__init__(client, listing_pages=listing_pages)
        self.repository = repository
        self.interval_seconds = interval_seconds
        self.article_refresh_seconds = article_refresh_seconds
        self.listing_refresh_seconds = listing_refresh_seconds
        self.now = now or datetime.now(UTC)
        self.stats = CollectionStats()
        self.pending: dict[str, FetchState] = {}

    def _count(self, **values: int) -> None:
        self.stats = self.stats.model_copy(
            update={key: getattr(self.stats, key) + value for key, value in values.items()}
        )

    def _retry_seconds(self, value: str | None) -> int:
        try:
            seconds = int(value or "300")
        except ValueError:
            try:
                seconds = int((parsedate_to_datetime(value or "") - self.now).total_seconds())
            except (ValueError, TypeError, OverflowError):
                seconds = 300
        return max(60, min(seconds, 86400))

    async def fetch_conditional(self, url: str, state: FetchState | None = None) -> FetchResponse:
        url = canonical_url(url)
        headers: dict[str, str] = {}
        if state:
            if state.etag:
                headers["If-None-Match"] = state.etag
            elif state.last_modified:
                headers["If-Modified-Since"] = state.last_modified
        for _ in range(4):
            self._count(http_requests=1)
            async with self.client.stream(
                "GET", url, headers=headers, follow_redirects=False, timeout=20
            ) as response:
                if response.status_code == 429 or (
                    response.status_code == 503 and response.headers.get("Retry-After")
                ):
                    raise SourceCooldownError(
                        self._retry_seconds(response.headers.get("Retry-After"))
                    )
                if response.status_code == 304:
                    if not headers:
                        raise ValueError("304 without a conditional request")
                    assert state is not None
                    self._count(not_modified=1)
                    return FetchResponse(
                        not_modified=True,
                        etag=response.headers.get("etag") or state.etag,
                        last_modified=response.headers.get("last-modified") or state.last_modified,
                    )
                if response.is_redirect:
                    target = canonical_url(urljoin(url, response.headers.get("location", "")))
                    if urlsplit(target).hostname != urlsplit(url).hostname:
                        headers = {}
                    url = target
                    continue
                response.raise_for_status()
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    self._count(downloaded_bytes=len(chunk))
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        raise ValueError("News response exceeds size limit")
                return FetchResponse(
                    body=bytes(data),
                    etag=response.headers.get("etag"),
                    last_modified=response.headers.get("last-modified"),
                )
        raise ValueError("Too many news redirects")

    async def fetch(self, url: str) -> bytes:
        return (await self.fetch_conditional(url)).body

    async def _save(self, state: FetchState) -> None:
        await asyncio.to_thread(self.repository.save_fetch_state, state)

    async def _failure(
        self, url: str, kind: FetchKind, previous: FetchState | None, error: Exception
    ) -> None:
        failures = (previous.failures if previous else 0) + 1
        seconds = (
            error.seconds
            if isinstance(error, SourceCooldownError)
            else min(3600, 300 * 2 ** min(failures - 1, 4))
        )
        base = previous or FetchState(
            url=url, kind=kind, checked_at=self.now, next_check_at=self.now
        )
        await self._save(
            base.model_copy(
                update={
                    "checked_at": self.now,
                    "next_check_at": self.now + timedelta(seconds=seconds),
                    "failures": failures,
                    "error_code": type(error).__name__,
                }
            )
        )

    async def _discovery(self, name: str, listing: bool = False) -> tuple[FeedEntry, ...]:
        url = "https://www.interfax.ru/business/" if listing else FEEDS[name]
        kind: FetchKind = "listing" if listing else "feed"
        previous = await asyncio.to_thread(self.repository.get_fetch_state, url)
        if previous and previous.next_check_at > self.now:
            self._count(cached_discoveries=1)
            return tuple(entry for entry in previous.entries if publisher_entry(name, entry.url))
        try:
            if listing:
                entries = tuple(
                    FeedEntry(url=u, published_at=d) for u, d in await self.business_listing()
                )
                response = FetchResponse()
            else:
                response = await self.fetch_conditional(url, previous)
                entries = (
                    previous.entries
                    if response.not_modified and previous
                    else tuple(
                        FeedEntry(url=u, published_at=d)
                        for u, d in parse_feed(response.body)
                        if publisher_entry(name, u)
                    )
                )
            await self._save(
                FetchState(
                    url=url,
                    kind=kind,
                    checked_at=self.now,
                    next_check_at=self.now
                    + timedelta(
                        seconds=self.listing_refresh_seconds if listing else self.interval_seconds
                    ),
                    entries=entries,
                    etag=response.etag,
                    last_modified=response.last_modified,
                )
            )
            return entries
        except (httpx2.HTTPError, ValueError, ElementTree.ParseError, SourceCooldownError) as error:
            await self._failure(url, kind, previous, error)
            raise

    async def acknowledge(self, article: Article) -> None:
        # Called only AFTER the durable article insert. A crash can cause a harmless
        # repeated fetch, but cannot mark an unsaved article as successfully processed.
        await self._save(self.pending.pop(article.source.source_id))

    async def _article(self, entry: FeedEntry) -> Article | None:
        url = canonical_url(entry.url)
        previous = await asyncio.to_thread(self.repository.get_fetch_state, url)
        if previous is None:
            reference = await asyncio.to_thread(self.repository.latest_article_reference, url)
            if reference:
                checked = reference.fetched_at or self.now - timedelta(
                    seconds=self.article_refresh_seconds
                )
                previous = FetchState(
                    url=url,
                    kind="article",
                    checked_at=checked,
                    next_check_at=checked + timedelta(seconds=self.article_refresh_seconds),
                    source_id=reference.source_id,
                    published_at=reference.published_at,
                )
                await self._save(previous)
        if previous is None:
            previous = FetchState(
                url=url,
                kind="article",
                checked_at=self.now,
                next_check_at=self.now,
                published_at=entry.published_at,
            )
        parser_version = RETAIL_PARSER_VERSION if publisher_entry("retail", url) else None
        needs_reparse = previous.parser_version != parser_version
        if previous.next_check_at > self.now and (not needs_reparse or previous.error_code):
            self._count(skipped_recent=1)
            return None
        self._count(article_requests=1)
        try:
            response = await self.fetch_conditional(url, None if needs_reparse else previous)
            if (
                response.not_modified
                and await asyncio.to_thread(self.repository.latest_article_reference, url) is None
            ):
                response = await self.fetch_conditional(url)
            # An error record without an article is not a valid 304 cache entry.
            if response.not_modified and (previous is None or not previous.source_id):
                raise ValueError("304 without a saved article")
            if response.not_modified:
                assert previous is not None
                await self._save(
                    previous.model_copy(
                        update={
                            "checked_at": self.now,
                            "next_check_at": self.now
                            + timedelta(seconds=self.article_refresh_seconds),
                            "etag": response.etag,
                            "last_modified": response.last_modified,
                            "failures": 0,
                            "error_code": None,
                        }
                    )
                )
                return None
            published = entry.published_at or (previous.published_at if previous else None)
            article = parse_article(response.body.decode("utf-8-sig"), url, published, self.now)
            self.pending[article.source.source_id] = FetchState(
                parser_version=parser_version,
                url=url,
                kind="article",
                checked_at=self.now,
                next_check_at=self.now + timedelta(seconds=self.article_refresh_seconds),
                etag=response.etag,
                last_modified=response.last_modified,
                source_id=article.source.source_id,
                published_at=article.source.published_at,
            )
            return article
        except (httpx2.HTTPError, ValueError, SourceCooldownError) as error:
            await self._failure(url, "article", previous, error)
            raise

    async def collect(
        self, sources: tuple[str, ...], limit: int
    ) -> tuple[tuple[Article, ...], tuple[str, ...]]:
        if not 1 <= limit <= 500 or not sources or not set(sources) <= set(FEEDS):
            raise ValueError("Invalid collection parameters")
        articles: list[Article] = []
        errors: list[str] = []
        seen: set[str] = set()
        due = await asyncio.to_thread(self.repository.due_article_states, self.now, limit)
        for name in sources:
            feed_state = await asyncio.to_thread(self.repository.get_fetch_state, FEEDS[name])
            if feed_state and feed_state.error_code and feed_state.next_check_at > self.now:
                errors.append(name + ": source_backoff")
                continue
            entries: tuple[FeedEntry, ...] = ()
            try:
                entries = await self._discovery(name)
            except (
                httpx2.HTTPError,
                ValueError,
                ElementTree.ParseError,
                SourceCooldownError,
            ) as error:
                errors.append(name + ": feed_unavailable")
                cached = await asyncio.to_thread(self.repository.get_fetch_state, FEEDS[name])
                entries = cached.entries if cached else ()
                if isinstance(error, (SourceCooldownError, httpx2.TransportError)):
                    continue
            if name == "interfax" and self.listing_pages:
                try:
                    entries += await self._discovery(name, listing=True)
                except SourceCooldownError as error:
                    errors.append(name + ": source_cooldown")
                    latest = await asyncio.to_thread(self.repository.get_fetch_state, FEEDS[name])
                    await self._failure(FEEDS[name], "feed", latest, error)
                    continue
                except httpx2.TransportError as error:
                    errors.append(name + ": source_transport_error")
                    latest = await asyncio.to_thread(self.repository.get_fetch_state, FEEDS[name])
                    await self._failure(FEEDS[name], "feed", latest, error)
                    continue
                except (httpx2.HTTPError, ValueError):
                    errors.append(name + ": listing_unavailable")
                    cached_listing = await asyncio.to_thread(
                        self.repository.get_fetch_state, "https://www.interfax.ru/business/"
                    )
                    entries += cached_listing.entries if cached_listing else ()
            entries += tuple(
                FeedEntry(url=s.url, published_at=s.published_at)
                for s in due
                if publisher_entry(name, s.url)
            )
            attempted = 0
            for entry in entries:
                if entry.url in seen:
                    continue
                seen.add(entry.url)
                if (
                    attempted >= max(1, (limit + len(sources) - 1) // len(sources))
                    or self.stats.article_requests >= limit
                ):
                    break
                before = self.stats.article_requests
                try:
                    article = await self._article(entry)
                    if article:
                        articles.append(article)
                except SourceCooldownError as error:
                    errors.append(name + ": source_cooldown")
                    latest = await asyncio.to_thread(self.repository.get_fetch_state, FEEDS[name])
                    await self._failure(FEEDS[name], "feed", latest, error)
                    break
                except httpx2.TransportError as error:
                    errors.append(name + ": source_transport_error")
                    latest = await asyncio.to_thread(self.repository.get_fetch_state, FEEDS[name])
                    await self._failure(FEEDS[name], "feed", latest, error)
                    break
                except (httpx2.HTTPError, ValueError):
                    errors.append(name + ": article_unavailable")
                attempted += self.stats.article_requests - before
        return tuple(articles), tuple(errors)
