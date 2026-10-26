"""PostgreSQL storage, isolated from the PDF schema; explicit initialization only."""

import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg

from agent.contracts import AudienceRole, EventContext
from recommendations.article_models import CardPresentation, PreparedArticle
from recommendations.collection_models import ArticleReference, FetchState
from recommendations.impact import FEATURE_VERSION, ArticleFeatures, CompanyArticleAssessment
from recommendations.models import (
    Article,
    CompanyRecord,
    ExtractionRecord,
    SourceRecord,
    StoredEvent,
)
from recommendations.news import ALLOWED_HOSTS, RETAIL_PARSER_VERSION, digest
from recommendations.pagination import SnapshotStore
from recommendations.publishers import PUBLISHERS
from recommendations.refresh_models import FeedCache, RankingRun, RefreshJob
from recommendations.reranker_models import PairScore
from recommendations.semantic import VectorRecord


class Repository(SnapshotStore, Protocol):
    def get_company(self, company_id: str) -> CompanyRecord: ...
    def get_source(self, source_id: str) -> SourceRecord: ...
    def save_article(self, article: Article) -> None: ...
    def get_extraction(self, key: str) -> ExtractionRecord | None: ...
    def save_extraction(self, key: str, record: ExtractionRecord) -> None: ...
    def publish_events(
        self, article: Article, key: str, events: tuple[StoredEvent, ...]
    ) -> None: ...
    def invalidate_events(self, article: Article, key: str) -> None: ...
    def list_events(self, since: datetime, as_of: datetime) -> tuple[StoredEvent, ...]: ...
    def get_event(self, event_id: str, as_of: datetime) -> StoredEvent: ...


class PostgresRepository:
    def __init__(self, dsn: str) -> None:
        self._dsn = dsn

    def initialize(self) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(Path(__file__).with_name("schema.sql").read_text())

    def news_revision(self) -> str:
        import json

        with psycopg.connect(self._dsn) as c:
            rows = c.execute(
                "SELECT source_id,payload->>'content_sha256',payload->>'preparation_version',payload->>'embedding_model' FROM recommendations.article_cards ORDER BY source_id"
            ).fetchall()
        return digest(json.dumps(rows))

    def get_pair_scores(self, keys: tuple[str, ...]) -> tuple[PairScore, ...]:
        if not keys:
            return ()
        with psycopg.connect(self._dsn) as c:
            rows = c.execute(
                "SELECT payload::text FROM recommendations.pair_scores WHERE key=ANY(%s)",
                (list(keys),),
            ).fetchall()
        return tuple(PairScore.model_validate_json(r[0]) for r in rows)

    def save_pair_scores(self, scores: tuple[PairScore, ...]) -> None:
        with psycopg.connect(self._dsn) as c, c.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO recommendations.pair_scores (key,payload) VALUES (%s,%s::jsonb) ON CONFLICT DO NOTHING",
                [(r.key, r.model_dump_json()) for r in scores],
            )

    def touch_audience(self, company_id: str, role: AudienceRole, now: datetime) -> None:
        with psycopg.connect(self._dsn) as c:
            c.execute(
                "INSERT INTO recommendations.active_audiences VALUES (%s,%s,%s) ON CONFLICT (company_id,role) DO UPDATE SET last_seen=EXCLUDED.last_seen",
                (company_id, role, now),
            )

    def active_audiences(self, since: datetime) -> tuple[tuple[str, AudienceRole], ...]:
        from pydantic import TypeAdapter

        with psycopg.connect(self._dsn) as c:
            rows = c.execute(
                "SELECT company_id,role FROM recommendations.active_audiences WHERE last_seen >= %s ORDER BY last_seen DESC",
                (since,),
            ).fetchall()
        return tuple(
            (r[0], TypeAdapter[AudienceRole](AudienceRole).validate_python(r[1])) for r in rows
        )

    def enqueue_refresh(self, company_id: str, role: AudienceRole, revision: str) -> None:
        with psycopg.connect(self._dsn) as c:
            c.execute(
                "INSERT INTO recommendations.refresh_jobs (company_id,role,revision,state) VALUES (%s,%s,%s,'pending') ON CONFLICT (company_id,role) DO UPDATE SET revision=EXCLUDED.revision,state=CASE WHEN refresh_jobs.state='running' THEN 'running' WHEN refresh_jobs.state='failed' AND refresh_jobs.revision=EXCLUDED.revision AND refresh_jobs.retry_after>now() THEN 'failed' ELSE 'pending' END",
                (company_id, role, revision),
            )

    def claim_refresh(self, now: datetime) -> RefreshJob | None:
        from pydantic import TypeAdapter

        lease = str(uuid4())
        with psycopg.connect(self._dsn) as c:
            row = c.execute(
                "SELECT company_id,role,revision FROM recommendations.refresh_jobs WHERE state='pending' OR (state='failed' AND retry_after <= %s) OR (state='running' AND started_at < %s - interval '2 minutes') ORDER BY started_at NULLS FIRST,company_id,role LIMIT 1 FOR UPDATE SKIP LOCKED",
                (now, now),
            ).fetchone()
            if row is None:
                return None
            c.execute(
                "UPDATE recommendations.refresh_jobs SET state='running',lease=%s,started_at=%s WHERE company_id=%s AND role=%s",
                (lease, now, row[0], row[1]),
            )
        return RefreshJob(
            company_id=row[0],
            role=TypeAdapter[AudienceRole](AudienceRole).validate_python(row[1]),
            revision=row[2],
            lease=lease,
        )

    def finish_refresh(self, job: RefreshJob, *, failed: bool = False, retry: bool = False) -> None:
        with psycopg.connect(self._dsn) as c:
            c.execute(
                "UPDATE recommendations.refresh_jobs SET state=CASE WHEN %s OR revision<>%s THEN 'pending' WHEN %s THEN 'failed' ELSE 'completed' END,lease=NULL,retry_after=now()+interval '60 seconds' WHERE company_id=%s AND role=%s AND lease=%s",
                (retry, job.revision, failed, job.company_id, job.role, job.lease),
            )

    def get_feed_cache(self, company_id: str, role: AudienceRole) -> FeedCache | None:
        with psycopg.connect(self._dsn) as c:
            row = c.execute(
                "SELECT payload::text FROM recommendations.feed_cache WHERE company_id=%s AND role=%s",
                (company_id, role),
            ).fetchone()
        return FeedCache.model_validate_json(row[0]) if row else None

    def save_feed_cache(self, cache: FeedCache) -> None:
        role = cache.result.audience_role
        if role is None:
            raise ValueError("Background cache requires an audience role")
        with psycopg.connect(self._dsn) as c:
            c.execute(
                "INSERT INTO recommendations.feed_cache VALUES (%s,%s,%s::jsonb) ON CONFLICT (company_id,role) DO UPDATE SET payload=EXCLUDED.payload",
                (cache.result.company_id, role, cache.model_dump_json()),
            )

    def publish_feed_cache(self, job: RefreshJob, cache: FeedCache) -> bool:
        with psycopg.connect(self._dsn) as c:
            row = c.execute(
                "INSERT INTO recommendations.feed_cache SELECT company_id,role,%s::jsonb FROM recommendations.refresh_jobs WHERE company_id=%s AND role=%s AND lease=%s AND revision=%s ON CONFLICT (company_id,role) DO UPDATE SET payload=EXCLUDED.payload RETURNING company_id",
                (cache.model_dump_json(), job.company_id, job.role, job.lease, job.revision),
            ).fetchone()
        return row is not None

    def save_ranking_run(self, run: RankingRun) -> None:
        with psycopg.connect(self._dsn) as c:
            c.execute(
                "INSERT INTO recommendations.ranking_runs (run_id,payload) VALUES (%s,%s::jsonb)",
                (run.run_id, run.model_dump_json()),
            )

    def get_article_features(self, source_id: str) -> ArticleFeatures | None:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT payload::text FROM recommendations.article_features WHERE source_id=%s AND version=%s",
                (source_id, FEATURE_VERSION),
            ).fetchone()
        return ArticleFeatures.model_validate_json(row[0]) if row else None

    def save_article_features(self, features: ArticleFeatures) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "INSERT INTO recommendations.article_features VALUES (%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",
                (features.source_id, features.version, features.model_dump_json()),
            )

    def pending_article_features(self, limit: int) -> tuple[Article, ...]:
        with psycopg.connect(self._dsn) as connection:
            rows = connection.execute(
                "SELECT a.payload::text FROM recommendations.articles a WHERE NOT EXISTS "
                "(SELECT 1 FROM recommendations.article_features f WHERE f.source_id=a.source_id AND f.version=%s) "
                "ORDER BY a.source_id LIMIT %s",
                (FEATURE_VERSION, limit),
            ).fetchall()
        return tuple(Article.model_validate_json(row[0]) for row in rows)

    def get_assessment(self, key: str) -> CompanyArticleAssessment | None:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT payload::text FROM recommendations.company_article_assessments WHERE key=%s",
                (key,),
            ).fetchone()
        return CompanyArticleAssessment.model_validate_json(row[0]) if row else None

    def save_assessment(self, assessment: CompanyArticleAssessment) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "INSERT INTO recommendations.company_article_assessments (key,company_id,source_id,payload) "
                "VALUES (%s,%s,%s,%s::jsonb) ON CONFLICT DO NOTHING",
                (
                    assessment.key,
                    assessment.company_id,
                    assessment.source_id,
                    assessment.model_dump_json(),
                ),
            )

    def get_fetch_state(self, url: str) -> FetchState | None:
        with psycopg.connect(self._dsn) as c:
            row = c.execute(
                "SELECT payload::text FROM recommendations.fetch_states WHERE url=%s", (url,)
            ).fetchone()
        return FetchState.model_validate_json(row[0]) if row else None

    def bootstrap_fetch_states(self, refresh_seconds: int) -> None:
        pattern = (
            r"^https://(?:" + "|".join(re.escape(host) for host in sorted(ALLOWED_HOSTS)) + r")/"
        )
        # Existing installations also revalidate older articles no longer in RSS.
        # Metadata only; raw article HTML is never duplicated in this cache.
        with psycopg.connect(self._dsn) as c:
            c.execute(
                "WITH latest AS (SELECT DISTINCT ON (payload #>> '{source,url}') source_id, "
                "payload #>> '{source,url}' AS url, (payload #>> '{source,published_at}')::timestamptz AS published, "
                "coalesce((payload #>> '{source,fetched_at}')::timestamptz,now()-make_interval(secs=>%s)) AS fetched "
                "FROM recommendations.articles WHERE payload #>> '{source,url}' ~ %s "
                "AND payload #> '{source,pdf}' IS NULL "
                "ORDER BY payload #>> '{source,url}', (payload #>> '{source,fetched_at}')::timestamptz DESC NULLS LAST) "
                "INSERT INTO recommendations.fetch_states SELECT url,'article',fetched+make_interval(secs=>%s), "
                "jsonb_build_object('url',url,'kind','article','checked_at',fetched,'next_check_at',fetched+make_interval(secs=>%s), "
                "'source_id',source_id,'published_at',published) FROM latest ON CONFLICT (url) DO NOTHING",
                (refresh_seconds, pattern, refresh_seconds, refresh_seconds),
            )
            retail_pattern = (
                r"^https://(?:"
                + "|".join(re.escape(h) for h in PUBLISHERS["retail"].hosts)
                + r")/news/"
            )
            c.execute(
                "UPDATE recommendations.fetch_states SET next_check_at=least(next_check_at,now()), "
                "payload=jsonb_set(payload,'{next_check_at}',to_jsonb(least(next_check_at,now()))) "
                "WHERE kind='article' AND url ~ %s AND coalesce(payload->>'parser_version','')<>%s "
                "AND payload->>'error_code' IS NULL",
                (retail_pattern, RETAIL_PARSER_VERSION),
            )

    def save_fetch_state(self, state: FetchState) -> None:
        with psycopg.connect(self._dsn) as c:
            c.execute(
                "INSERT INTO recommendations.fetch_states VALUES (%s,%s,%s,%s::jsonb) "
                "ON CONFLICT (url) DO UPDATE SET kind=EXCLUDED.kind, next_check_at=EXCLUDED.next_check_at, payload=EXCLUDED.payload",
                (state.url, state.kind, state.next_check_at, state.model_dump_json()),
            )

    def latest_article_reference(self, url: str) -> ArticleReference | None:
        with psycopg.connect(self._dsn) as c:
            row = c.execute(
                "SELECT jsonb_build_object('source_id',source_id,'published_at',payload #> '{source,published_at}',"
                "'fetched_at',payload #> '{source,fetched_at}')::text FROM recommendations.articles "
                "WHERE payload #>> '{source,url}' = %s "
                "ORDER BY (payload #>> '{source,fetched_at}')::timestamptz DESC NULLS LAST, source_id DESC LIMIT 1",
                (url,),
            ).fetchone()
        return ArticleReference.model_validate_json(row[0]) if row else None

    def due_article_states(self, now: datetime, limit: int) -> tuple[FetchState, ...]:
        with psycopg.connect(self._dsn) as c:
            rows = c.execute(
                "SELECT payload::text FROM recommendations.fetch_states WHERE kind='article' "
                "AND next_check_at <= %s AND (payload->>'source_id' IS NOT NULL OR payload->>'error_code' IS NOT NULL) "
                "AND coalesce((payload->>'published_at')::timestamptz,(payload->>'checked_at')::timestamptz) BETWEEN %s - interval '30 days' AND %s "
                "ORDER BY next_check_at,url LIMIT %s",
                (now, now, now, limit),
            ).fetchall()
        return tuple(FetchState.model_validate_json(row[0]) for row in rows)

    def save_page_snapshot(self, key: str, expires_at: datetime, payload: str) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "DELETE FROM recommendations.page_snapshots WHERE expires_at <= now()"
            )
            connection.execute(
                "INSERT INTO recommendations.page_snapshots (key, expires_at, payload) "
                "VALUES (%s, %s, %s::jsonb)",
                (key, expires_at, payload),
            )

    def get_page_snapshot(self, key: str, now: datetime) -> str | None:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT payload::text FROM recommendations.page_snapshots "
                "WHERE key = %s AND expires_at > %s",
                (key, now),
            ).fetchone()
        return str(row[0]) if row else None

    def get_vectors(self, keys: tuple[str, ...]) -> tuple[VectorRecord, ...]:
        if not keys:
            return ()
        with psycopg.connect(self._dsn) as connection:
            rows = connection.execute(
                "SELECT payload::text FROM recommendations.embeddings WHERE key = ANY(%s)",
                (list(keys),),
            ).fetchall()
        return tuple(VectorRecord.model_validate_json(row[0]) for row in rows)

    def save_vectors(self, records: tuple[VectorRecord, ...]) -> None:
        with psycopg.connect(self._dsn) as connection, connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO recommendations.embeddings (key, payload) VALUES (%s, %s::jsonb) "
                "ON CONFLICT (key) DO NOTHING",
                ((record.key, record.model_dump_json()) for record in records),
            )

    def save_companies(self, digest: str, records: tuple[CompanyRecord, ...]) -> None:
        # All rows and the active snapshot switch are one transaction.
        with psycopg.connect(self._dsn) as connection, connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO recommendations.companies (snapshot, company_id, source_id, payload) "
                "VALUES (%s, %s, %s, %s::jsonb) ON CONFLICT (snapshot, company_id) "
                "DO UPDATE SET payload = EXCLUDED.payload",
                (
                    (digest, record.company_id, record.source.source_id, record.model_dump_json())
                    for record in records
                ),
            )
            cursor.execute(
                "INSERT INTO recommendations.state (name, value) VALUES ('company_snapshot', %s) "
                "ON CONFLICT (name) DO UPDATE SET value = EXCLUDED.value",
                (digest,),
            )

    def get_company(self, company_id: str) -> CompanyRecord:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT payload::text FROM recommendations.companies WHERE company_id = %s "
                "AND snapshot = (SELECT value FROM recommendations.state WHERE name = 'company_snapshot')",
                (company_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown company: {company_id}")
        return CompanyRecord.model_validate_json(row[0])

    def get_source(self, source_id: str) -> SourceRecord:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT payload->'source' FROM recommendations.articles WHERE source_id = %s "
                "UNION ALL SELECT payload->'source' FROM recommendations.companies WHERE source_id = %s LIMIT 1",
                (source_id, source_id),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown source: {source_id}")
        return SourceRecord.model_validate(row[0])

    def save_article(self, article: Article) -> None:
        self.insert_article(article)

    def insert_article(self, article: Article) -> bool:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "INSERT INTO recommendations.articles (source_id, payload) VALUES (%s, %s::jsonb) "
                "ON CONFLICT (source_id) DO NOTHING RETURNING source_id",
                (article.source.source_id, article.model_dump_json()),
            ).fetchone()
        return row is not None

    def pending_cards(self, version: str, model: str, limit: int) -> tuple[Article, ...]:
        with psycopg.connect(self._dsn) as connection:
            rows = connection.execute(
                "SELECT a.payload::text FROM recommendations.articles a "
                "LEFT JOIN recommendations.article_cards c USING (source_id) "
                "LEFT JOIN recommendations.card_failures f USING (source_id) "
                "WHERE (c.source_id IS NULL OR c.payload->>'preparation_version' <> %s "
                "OR c.payload->>'embedding_model' <> %s "
                "OR c.payload->>'content_sha256' <> a.payload->>'content_sha256') "
                "AND (f.source_id IS NULL OR f.preparation_version <> %s OR f.embedding_model <> %s "
                "OR (f.attempts < 3 AND f.retry_after <= now())) "
                "ORDER BY (a.payload #>> '{source,published_at}')::timestamptz DESC NULLS LAST, a.source_id "
                "LIMIT %s",
                (version, model, version, model, limit),
            ).fetchall()
        return tuple(Article.model_validate_json(row[0]) for row in rows)

    def save_card(self, card: CardPresentation) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "INSERT INTO recommendations.article_cards (source_id, payload) VALUES (%s, %s::jsonb) "
                "ON CONFLICT (source_id) DO UPDATE SET payload=EXCLUDED.payload",
                (card.source_id, card.model_dump_json()),
            )
            connection.execute(
                "DELETE FROM recommendations.card_failures WHERE source_id=%s", (card.source_id,)
            )

    def save_card_failure(self, source_id: str, version: str, model: str, code: str) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "INSERT INTO recommendations.card_failures VALUES (%s,%s,%s,1,now()+interval '1 hour',%s) "
                "ON CONFLICT (source_id) DO UPDATE SET preparation_version=EXCLUDED.preparation_version, "
                "embedding_model=EXCLUDED.embedding_model, retry_after=EXCLUDED.retry_after, "
                "error_code=EXCLUDED.error_code, attempts=CASE WHEN "
                "card_failures.preparation_version=EXCLUDED.preparation_version AND "
                "card_failures.embedding_model=EXCLUDED.embedding_model THEN card_failures.attempts+1 ELSE 1 END",
                (source_id, version, model, code),
            )

    def list_cards(self) -> tuple[PreparedArticle, ...]:
        with psycopg.connect(self._dsn) as connection:
            rows = connection.execute(
                "SELECT a.payload::text,c.payload::text FROM recommendations.article_cards c "
                "JOIN recommendations.articles a USING (source_id) ORDER BY a.source_id"
            ).fetchall()
        return tuple(
            PreparedArticle(
                article=Article.model_validate_json(row[0]),
                card=CardPresentation.model_validate_json(row[1]),
            )
            for row in rows
        )

    def get_card(self, source_id: str) -> PreparedArticle:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT a.payload::text,c.payload::text FROM recommendations.article_cards c "
                "JOIN recommendations.articles a USING (source_id) WHERE source_id=%s",
                (source_id,),
            ).fetchone()
        if row is None:
            raise KeyError("Unknown prepared article")
        return PreparedArticle(
            article=Article.model_validate_json(row[0]),
            card=CardPresentation.model_validate_json(row[1]),
        )

    def save_pipeline_run(self, run_id: str, payload: str) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "DELETE FROM recommendations.pipeline_runs WHERE created_at < now()-interval '30 days'"
            )
            connection.execute(
                "INSERT INTO recommendations.pipeline_runs (run_id,payload) VALUES (%s,%s::jsonb)",
                (run_id, payload),
            )

    def get_extraction(self, key: str) -> ExtractionRecord | None:
        with psycopg.connect(self._dsn) as connection:
            row = connection.execute(
                "SELECT payload::text FROM recommendations.extractions WHERE key = %s", (key,)
            ).fetchone()
        return ExtractionRecord.model_validate_json(row[0]) if row else None

    def save_extraction(self, key: str, record: ExtractionRecord) -> None:
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "INSERT INTO recommendations.extractions (key, payload) VALUES (%s, %s::jsonb) "
                "ON CONFLICT (key) DO UPDATE SET payload = EXCLUDED.payload",
                (key, record.model_dump_json()),
            )

    def publish_events(self, article: Article, key: str, events: tuple[StoredEvent, ...]) -> None:
        with psycopg.connect(self._dsn) as connection, connection.cursor() as cursor:
            # Replace the validated view atomically; raw article/model responses remain stored.
            # A newly rejected candidate must not survive a revalidation of the same cache key.
            cursor.execute(
                "DELETE FROM recommendations.events WHERE source_id = %s AND extraction_key = %s",
                (article.source.source_id, key),
            )
            cursor.executemany(
                "INSERT INTO recommendations.events (event_id, source_id, extraction_key, published_at, payload) "
                "VALUES (%s, %s, %s, %s, %s::jsonb) ON CONFLICT DO NOTHING",
                (
                    (
                        event.event_id,
                        article.source.source_id,
                        key,
                        event.published_at,
                        event.model_dump_json(),
                    )
                    for event in events
                ),
            )
            cursor.execute(
                "UPDATE recommendations.articles SET extraction_key = %s WHERE source_id = %s",
                (key, article.source.source_id),
            )

    def invalidate_events(self, article: Article, key: str) -> None:
        # Invalidating a trial must not activate it or hide another model's valid view.
        with psycopg.connect(self._dsn) as connection:
            connection.execute(
                "DELETE FROM recommendations.events WHERE source_id = %s AND extraction_key = %s",
                (article.source.source_id, key),
            )

    def _events(
        self, as_of: datetime, since: datetime | None = None, event_id: str | None = None
    ) -> tuple[StoredEvent, ...]:
        with psycopg.connect(self._dsn) as connection:
            rows = connection.execute(
                "WITH available AS (SELECT e.* FROM recommendations.events e "
                "JOIN recommendations.articles a ON a.source_id = e.source_id AND a.extraction_key = e.extraction_key "
                "WHERE e.published_at <= %s OR e.published_at IS NULL), "
                "eligible AS (SELECT event_id FROM available GROUP BY event_id "
                "HAVING (%s::timestamptz IS NULL OR min(published_at) >= %s)) "
                "SELECT payload::text FROM available WHERE event_id IN (SELECT event_id FROM eligible) "
                "AND (%s::text IS NULL OR event_id = %s) ORDER BY published_at NULLS LAST, source_id",
                (as_of, since, since, event_id, event_id),
            ).fetchall()
        return merge_events(tuple(StoredEvent.model_validate_json(row[0]) for row in rows))

    def list_events(self, since: datetime, as_of: datetime) -> tuple[StoredEvent, ...]:
        return self._events(as_of=as_of, since=since)

    def get_event(self, event_id: str, as_of: datetime) -> StoredEvent:
        events = self._events(as_of=as_of, event_id=event_id)
        if not events:
            raise KeyError(f"Unknown event: {event_id}")
        return events[0]


def merge_events(events: tuple[StoredEvent, ...]) -> tuple[StoredEvent, ...]:
    grouped: dict[str, list[StoredEvent]] = defaultdict(list)
    for event in events:
        grouped[event.event_id].append(event)
    result: list[StoredEvent] = []
    for event_id, contributions in grouped.items():
        first = contributions[0]
        facts = {fact.id: fact for event in contributions for fact in event.context.facts}
        dates = [event.published_at for event in contributions if event.published_at is not None]
        published = min(dates) if dates else None
        details = first.details.model_copy(
            update={
                "channels": tuple(
                    sorted(
                        {channel for event in contributions for channel in event.details.channels}
                    )
                )
            }
        )
        result.append(
            StoredEvent(
                event_id=event_id,
                details=details,
                published_at=published,
                context=EventContext(
                    event_id=event_id,
                    facts=tuple(facts.values()),
                    published_at=published.astimezone(ZoneInfo("Europe/Moscow")).date()
                    if published
                    else None,
                    occurred_at=first.context.occurred_at,
                ),
            )
        )
    return tuple(result)
