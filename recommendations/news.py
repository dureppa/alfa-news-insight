"""Bounded fetches from configured public feeds; no model-selected URLs."""

import hashlib
import json
import re
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree

import httpx2
from bs4 import BeautifulSoup

from recommendations.models import Article, SourceRecord
from recommendations.publishers import PUBLISHERS, publisher_entry, publisher_for

FEEDS = {key: publisher.feed for key, publisher in PUBLISHERS.items()}
ALLOWED_HOSTS = {host for publisher in PUBLISHERS.values() for host in publisher.hosts}
MAX_BYTES = 2_000_000
RETAIL_PARSER_VERSION = "retail-body-v2-inline-links"


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def canonical_url(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme != "https"
        or parts.hostname not in ALLOWED_HOSTS
        or parts.username
        or parts.password
        or parts.port not in {None, 443}
    ):
        raise ValueError("News URL must use HTTPS on a configured publisher host")
    query = urlencode(
        sorted(
            (key, item)
            for key, item in parse_qsl(parts.query, keep_blank_values=True)
            if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}
        )
    )
    return urlunsplit(("https", parts.netloc.lower(), parts.path or "/", query, ""))


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    return parsed.astimezone(UTC) if parsed.tzinfo is not None else None


def parse_feed(content: bytes) -> tuple[tuple[str, datetime | None], ...]:
    if (
        len(content) > MAX_BYTES
        or b"<!DOCTYPE" in content.upper()
        or b"<!ENTITY" in content.upper()
    ):
        raise ValueError("Oversized or unsafe RSS")
    root = ElementTree.fromstring(content)
    results: list[tuple[str, datetime | None]] = []
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1] != "item":
            continue
        fields = {child.tag.rsplit("}", 1)[-1]: child.text for child in item}
        link = (fields.get("link") or "").strip()
        try:
            url = canonical_url(link)
        except ValueError:
            continue
        results.append((url, parse_date(fields.get("pubDate"))))
    return tuple(dict.fromkeys(results))


def parse_article(
    html: str, url: str, published_at: datetime | None, fetched_at: datetime
) -> Article:
    url = canonical_url(url)
    soup = BeautifulSoup(html, "html.parser")
    # Publisher selectors avoid turning navigation or related stories into event facts.
    publisher = publisher_for(url)
    assert publisher is not None
    selector = publisher.body_selector
    body = (
        soup.select_one(selector)
        or soup.select_one('[itemprop="articleBody"]')
        or soup.find("article")
    )
    if body is None:
        raise ValueError("Article body was not found")
    for unwanted in body.select("script, style, nav, aside, footer"):
        unwanted.decompose()
    if publisher.name == "Retail.ru":
        # Retail embeds related-story links and photo credits inside articleBody.
        # Remove only standalone internal link headings, preserving prose links.
        for block in body.select("h4, h5"):
            anchors = block.select("a[href]")
            linked_title = False
            if len(anchors) == 1 and block.get_text(" ", strip=True) == anchors[0].get_text(
                " ", strip=True
            ):
                href = anchors[0].get("href")
                if isinstance(href, str):
                    parts = urlsplit(urljoin(url, href))
                    linked_title = parts.hostname in publisher.hosts and parts.path.startswith(
                        ("/news/", "/cases/")
                    )
            credit = block.name == "h5" and re.search(
                r"shutterstock|foto?dom|footodom|^фото\s*:",
                block.get_text(" ", strip=True),
                re.IGNORECASE,
            )
            if linked_title or credit:
                block.decompose()
    text = body.get_text("\n", strip=True)
    heading = soup.find("h1") or soup.find("title")
    title = heading.get_text(" ", strip=True) if heading else ""
    if not text.strip() or not title:
        raise ValueError("Article has no title or text")
    # Include the real page heading so quoted forecast wording is retained.
    text = title + "\n" + text
    if published_at is None:
        meta = soup.select_one(
            'meta[property="article:published_time"], meta[itemprop="datePublished"], time[datetime]'
        )
        if meta is not None:
            value = meta.get("content") or meta.get("datetime")
            published_at = parse_date(value if isinstance(value, str) else None)
    content_hash = digest(text)
    identity = json.dumps((url, content_hash, published_at.isoformat() if published_at else None))
    return Article(
        source=SourceRecord(
            source_id=f"news:{digest(identity)}",
            kind="news",
            title=title,
            text=text,
            url=url,
            published_at=published_at,
            fetched_at=fetched_at,
        ),
        content_sha256=content_hash,
    )


class NewsCollector:
    def __init__(self, client: httpx2.AsyncClient, *, listing_pages: int = 0) -> None:
        if not 0 <= listing_pages <= 5:
            raise ValueError("Listing pages must be 0..5")
        self.client = client
        self.listing_pages = listing_pages

    async def fetch(self, url: str) -> bytes:
        url = canonical_url(url)
        # Validate every redirect; never follow a publisher link to arbitrary hosts.
        for _ in range(4):
            async with self.client.stream(
                "GET", url, follow_redirects=False, timeout=20
            ) as response:
                if response.is_redirect:
                    url = canonical_url(urljoin(url, response.headers.get("location", "")))
                    continue
                response.raise_for_status()
                chunks = bytearray()
                async for chunk in response.aiter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > MAX_BYTES:
                        raise ValueError("News response exceeds the size limit")
                return bytes(chunks)
        raise ValueError("Too many news redirects")

    async def business_listing(self) -> tuple[tuple[str, datetime | None], ...]:
        links: list[tuple[str, datetime | None]] = []
        page_url = "https://www.interfax.ru/business/"
        seen_pages: set[str] = set()
        for _ in range(max(1, self.listing_pages)):
            if page_url in seen_pages:
                break
            seen_pages.add(page_url)
            soup = BeautifulSoup(await self.fetch(page_url), "html.parser")
            for anchor in soup.select("a[href]"):
                href = anchor.get("href")
                if not isinstance(href, str):
                    continue
                url = urljoin("https://www.interfax.ru/", href)
                parts = urlsplit(url)
                if (
                    parts.hostname in {"interfax.ru", "www.interfax.ru"}
                    and parts.path.startswith("/business/")
                    and parts.path.rstrip("/").rsplit("/", 1)[-1].isdigit()
                ):
                    links.append((canonical_url(url), None))
            times = soup.select(".timeline time[datetime], time[datetime]")
            stamp = times[-1].get("datetime") if times else None
            # Public "load more" endpoint, using only a timestamp present on the page.
            if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", stamp):
                break
            page_url = "https://www.interfax.ru/business/timeline/" + stamp
        return tuple(dict.fromkeys(links))

    async def collect(
        self, sources: tuple[str, ...], limit: int
    ) -> tuple[tuple[Article, ...], tuple[str, ...]]:
        if not 1 <= limit <= 500:
            raise ValueError("News limit must be 1..500")
        articles: list[Article] = []
        errors: list[str] = []
        seen: set[str] = set()
        for name in sources:
            if name not in FEEDS:
                raise ValueError("Unknown news source")
            try:
                entries = parse_feed(await self.fetch(FEEDS[name]))
                entries = tuple(entry for entry in entries if publisher_entry(name, entry[0]))
            except (httpx2.HTTPError, ValueError, ElementTree.ParseError):
                errors.append(f"{name}: feed_unavailable")
                continue
            if name == "interfax" and (not entries or self.listing_pages):
                try:
                    by_url: dict[str, datetime | None] = {}
                    for entry_url, entry_date in (*entries, *await self.business_listing()):
                        by_url.setdefault(entry_url, entry_date)
                    entries = tuple(by_url.items())
                except (httpx2.HTTPError, ValueError):
                    errors.append("interfax: business_listing_unavailable")
            per_source = max(1, (limit + len(sources) - 1) // len(sources))
            for url, published in entries[:per_source]:
                if len(articles) >= limit:
                    break
                if url in seen:
                    continue
                seen.add(url)
                try:
                    html = (await self.fetch(url)).decode("utf-8-sig")
                    articles.append(parse_article(html, url, published, datetime.now(UTC)))
                except (httpx2.HTTPError, ValueError, UnicodeError):
                    errors.append(f"{name}: article_unavailable")
        return tuple(articles), tuple(errors)
