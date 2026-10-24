"""Operator CLI status. No company data, credentials, downloads or model loading."""

from datetime import UTC, datetime, timedelta

import psycopg
from pydantic import AwareDatetime

from agent.contracts import AgentModel
from recommendations.encoder import MODEL_ID
from recommendations.pipeline import PIPELINE_LOCK, PipelineReport
from recommendations.preview import PREPARATION_VERSION


class PipelineStatus(AgentModel):
    checked_at: AwareDatetime
    database_bytes: int
    recommendation_bytes: int
    article_bytes: int
    embedding_bytes: int
    articles: int
    prepared_cards: int
    pending_cards: int
    failed_cards: int
    source_errors: int
    latest_publication_at: AwareDatetime | None
    latest_run: PipelineReport | None
    last_success_at: AwareDatetime | None
    worker_active: bool
    collection_stale: bool


def pipeline_status(dsn: str, interval_seconds: int = 300) -> PipelineStatus:
    now = datetime.now(UTC)
    with psycopg.connect(dsn) as c:
        sizes = c.execute(
            "SELECT pg_database_size(current_database()), "
            "(SELECT coalesce(sum(pg_total_relation_size(t.oid)),0)::bigint FROM pg_class t "
            "JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='recommendations' AND t.relkind='r'), "
            "pg_total_relation_size('recommendations.articles')+pg_total_relation_size('recommendations.article_cards'), "
            "pg_total_relation_size('recommendations.embeddings')"
        ).fetchone()
        counts = c.execute(
            "SELECT (SELECT count(*) FROM recommendations.articles), "
            "count(*) FILTER (WHERE c.payload->>'preparation_version'=%s AND c.payload->>'embedding_model'=%s), "
            "count(*) FILTER (WHERE c.source_id IS NULL OR c.payload->>'preparation_version'<>%s OR c.payload->>'embedding_model'<>%s), "
            "max((a.payload #>> '{source,published_at}')::timestamptz) "
            "FROM recommendations.articles a LEFT JOIN recommendations.article_cards c USING(source_id)",
            (PREPARATION_VERSION, MODEL_ID, PREPARATION_VERSION, MODEL_ID),
        ).fetchone()
        failed = c.execute("SELECT count(*) FROM recommendations.card_failures").fetchone()
        source_errors = c.execute(
            "SELECT count(*) FROM recommendations.fetch_states WHERE payload->>'error_code' IS NOT NULL"
        ).fetchone()
        latest = c.execute(
            "SELECT payload::text FROM recommendations.pipeline_runs WHERE payload->>'state'<>'locked' "
            "ORDER BY created_at DESC,run_id DESC LIMIT 1"
        ).fetchone()
        success = c.execute(
            "SELECT max((payload->>'started_at')::timestamptz) FROM recommendations.pipeline_runs "
            "WHERE payload->>'state'='completed' AND coalesce(payload->>'mode','collection')='collection'"
        ).fetchone()
        active = c.execute(
            "SELECT EXISTS(SELECT 1 FROM pg_locks WHERE locktype='advisory' AND granted "
            "AND database=(SELECT oid FROM pg_database WHERE datname=current_database()) AND classid=%s AND objid=%s)",
            (PIPELINE_LOCK >> 32, PIPELINE_LOCK & 0xFFFFFFFF),
        ).fetchone()
    assert (
        sizes is not None
        and counts is not None
        and failed is not None
        and source_errors is not None
        and success is not None
        and active is not None
    )
    last_success: datetime | None = success[0]
    return PipelineStatus(
        checked_at=now,
        database_bytes=sizes[0],
        recommendation_bytes=sizes[1],
        article_bytes=sizes[2],
        embedding_bytes=sizes[3],
        articles=counts[0],
        prepared_cards=counts[1],
        pending_cards=counts[2],
        failed_cards=failed[0],
        source_errors=source_errors[0],
        latest_publication_at=counts[3],
        latest_run=PipelineReport.model_validate_json(latest[0]) if latest else None,
        last_success_at=last_success,
        worker_active=active[0],
        collection_stale=last_success is None
        or now - last_success > timedelta(seconds=interval_seconds * 2 + 60),
    )
