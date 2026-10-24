from datetime import UTC, datetime, timedelta

import pytest

from recommendations.companies import PRODUCT_FIELDS, normalize_company
from recommendations.extraction import materialize, validate_batch
from recommendations.models import (
    Article,
    CompanyRecord,
    ExtractedBatch,
    ExtractedEvent,
    ExtractionRecord,
    SourceRecord,
    StoredEvent,
)
from recommendations.news import digest
from recommendations.storage import Repository, merge_events

NOW = datetime(2026, 10, 22, tzinfo=UTC)


def company(company_id: str = "U_UNIT", **overrides: str) -> CompanyRecord:
    row = {
        "SYNTHETIC_U": company_id,
        "MAINOKVED_CODE": "41.20",
        "MAINOKVED_NAME": "Строительство жилых и нежилых зданий",
        "FTS_FLAG": "1.0",
        "FTS_COUNTRY_NAME": "КИТАЙ",
        "CITY": "г. Москва",
        "REGION": "Москва",
        "REVENUE_COMPANY": "1000.0",
        **dict.fromkeys(PRODUCT_FIELDS, "0.0"),
        "CL_PRODUCT_LOA_MARK": "1.0",
        **overrides,
    }
    return normalize_company(company_id, [(2, row)], "a" * 64, "unit-input.csv")


def article(
    text: str, url: str = "https://www.cbr.ru/press/unit", published: datetime | None = NOW
) -> Article:
    return Article(
        source=SourceRecord(
            source_id="news:" + digest(url + text),
            kind="news",
            title="Unit test",
            text=text,
            url=url,
            published_at=published,
            fetched_at=NOW,
        ),
        content_sha256=digest(text),
    )


def extracted(kind: str = "rate") -> tuple[Article, ExtractedBatch]:
    text = {
        "rate": "Банк 20 октября 2026 сохранил ключевую ставку 14%.",
        "strategy": "Банк 20 октября 2026 объявил поддержку строительства на 14%.",
        "risk": "Банк 20 октября 2026 ввёл ограничения торговли с КИТАЕМ на 14%.",
        "irrelevant": "Банк 20 октября 2026 изменил регулирование IT на 14%.",
    }[kind]
    topic = (
        "interest_rate"
        if kind == "rate"
        else "trade_restriction"
        if kind == "risk"
        else "industry_regulation"
    )
    channels = (
        ("financing", "liquidity")
        if kind == "rate"
        else ("trade",)
        if kind == "risk"
        else ("strategy",)
    )
    event = ExtractedEvent.model_validate(
        {
            "topic": topic,
            "channels": channels,
            "status": "occurred",
            "coverage": "sector" if kind in {"strategy", "irrelevant"} else "market",
            "coverage_quote": "Банк",
            "subject": {"value": "Банк", "quote": text},
            "action": kind,
            "status_quote": text,
            "occurred_at": "2026-10-20",
            "date_quote": text,
            "key_values": [{"value": "14%", "quote": text}],
            "sectors": [{"value": "construction" if kind == "strategy" else "it", "quote": text}]
            if kind in {"strategy", "irrelevant"}
            else [],
            "countries": [{"value": "КИТАЙ", "quote": text}] if kind == "risk" else [],
            "facts": [text],
        }
    )
    return article(text, f"https://www.cbr.ru/press/{kind}"), ExtractedBatch(events=(event,))


def stored(kind: str = "rate") -> StoredEvent:
    item, batch = extracted(kind)
    return materialize(item, validate_batch(batch, item))[0]


class MemoryRepository:
    """Test double; PostgreSQL behavior is checked separately against real SQL."""

    def __init__(self) -> None:
        self.companies: dict[str, CompanyRecord] = {}
        self.articles: dict[str, Article] = {}
        self.extractions: dict[str, ExtractionRecord] = {}
        self.events: dict[tuple[str, str], StoredEvent] = {}
        self.active_extractions: dict[str, str] = {}
        self.page_snapshots: dict[str, tuple[datetime, str]] = {}

    def save_page_snapshot(self, key: str, expires_at: datetime, payload: str) -> None:
        self.page_snapshots[key] = (expires_at, payload)

    def get_page_snapshot(self, key: str, now: datetime) -> str | None:
        entry = self.page_snapshots.get(key)
        return entry[1] if entry and entry[0] > now else None

    def get_company(self, company_id: str) -> CompanyRecord:
        return self.companies[company_id]

    def get_source(self, source_id: str) -> SourceRecord:
        for record in self.companies.values():
            if record.source.source_id == source_id:
                return record.source
        return self.articles[source_id].source

    def save_article(self, item: Article) -> None:
        self.articles[item.source.source_id] = item

    def get_extraction(self, key: str) -> ExtractionRecord | None:
        return self.extractions.get(key)

    def save_extraction(self, key: str, record: ExtractionRecord) -> None:
        self.extractions[key] = record

    def publish_events(self, item: Article, key: str, events: tuple[StoredEvent, ...]) -> None:
        self.events = {
            pair: event for pair, event in self.events.items() if pair[1] != item.source.source_id
        }
        self.events.update({(event.event_id, item.source.source_id): event for event in events})
        self.active_extractions[item.source.source_id] = key

    def invalidate_events(self, item: Article, key: str) -> None:
        if self.active_extractions.get(item.source.source_id) == key:
            self.events = {
                pair: event
                for pair, event in self.events.items()
                if pair[1] != item.source.source_id
            }

    def list_events(self, since: datetime, as_of: datetime) -> tuple[StoredEvent, ...]:
        return tuple(
            event
            for event in merge_events(tuple(self.events.values()))
            if event.published_at is not None and since <= event.published_at <= as_of
        )

    def get_event(self, event_id: str, as_of: datetime) -> StoredEvent:
        found = next(
            (
                event
                for event in merge_events(tuple(self.events.values()))
                if event.event_id == event_id
            ),
            None,
        )
        if found is None:
            raise KeyError(event_id)
        return found


def populate_events(repository: Repository, count: int) -> tuple[str, ...]:
    """Distinct controlled events for testing page boundaries, not a quality dataset."""
    item, batch = extracted()
    repository.save_extraction(
        "pagination-unit",
        ExtractionRecord(state="completed", model="unit", prompt_version="unit", batch=batch),
    )
    ids: list[str] = []
    for index in range(count):
        when = NOW - timedelta(minutes=index)
        source = item.source.model_copy(
            update={"source_id": f"page-source:{index}", "published_at": when}
        )
        current = item.model_copy(update={"source": source})
        raw = materialize(current, batch)[0]
        event_id = f"page-event:{index:04d}"
        event = raw.model_copy(
            update={
                "event_id": event_id,
                "context": raw.context.model_copy(update={"event_id": event_id}),
            }
        )
        repository.save_article(current)
        repository.publish_events(current, "pagination-unit", (event,))
        ids.append(event_id)
    return tuple(ids)


@pytest.fixture
def repository() -> MemoryRepository:
    result = MemoryRepository()
    record = company()
    result.companies[record.company_id] = record
    for kind in ("rate", "strategy", "risk", "irrelevant"):
        item, batch = extracted(kind)
        result.save_article(item)
        result.publish_events(item, "unit", materialize(item, batch))
    return result
