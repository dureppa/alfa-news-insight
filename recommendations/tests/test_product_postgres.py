import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest

from backend.telemetry import PostgresTelemetry, initialize
from backend.telemetry_models import ExposureCard, FeedRequest, ViewEventIn
from recommendations.monitoring import daily_report, health_check, tick, usage_summary
from recommendations.storage import PostgresRepository

pytest_plugins = ["recommendations.tests.test_postgres"]


def test_product_context_dedup_owner_session_and_daily_denominators(
    postgres: PostgresRepository,
) -> None:
    dsn = os.environ["RECOMMENDATIONS_TEST_DATABASE_URL"]
    initialize(dsn)
    with psycopg.connect(dsn) as c:
        c.execute(
            "TRUNCATE app.feed_requests, app.feed_events, app.quality_daily_reports, app.quality_health CASCADE"
        )
    telemetry = PostgresTelemetry(dsn)
    now = datetime.now(UTC)
    req = FeedRequest(
        owner="anonymous-test-owner",
        company_id="U_TEST",
        role="finance",
        feed="relevant",
        ranking_version="v3",
        created_at=now,
        elapsed_ms=50,
        cards=(ExposureCard(card_id="article", source_id="source", position=1),),
    )
    telemetry.issue(req)
    second = req.model_copy(update={"id": uuid4(), "created_at": now + timedelta(seconds=1)})
    telemetry.issue(second)
    impression = ViewEventIn(
        event_id=uuid4(),
        request_id=req.id,
        card_id="article",
        kind="impression",
        visible_ms=1000,
        visible_fraction=0.5,
    )
    opened = ViewEventIn(event_id=uuid4(), request_id=req.id, card_id="article", kind="open")
    with pytest.raises(ValueError):
        telemetry.accept("foreign", (impression,), now + timedelta(seconds=2))
    assert telemetry.accept(req.owner, (impression, opened), now + timedelta(seconds=2)) == 2
    assert telemetry.accept(req.owner, (impression,), now + timedelta(seconds=3)) == 0
    telemetry.action(req.owner, req.id, "article", "useful", now + timedelta(seconds=3))
    telemetry.action(req.owner, req.id, "article", "save", now + timedelta(seconds=4))
    from recommendations.monitoring import MOSCOW

    report = daily_report(dsn, now.astimezone(MOSCOW).date())
    metrics = report["metrics"]
    assert isinstance(metrics, dict)
    all_metrics = metrics["all"]
    assert all_metrics["requests"] == 2 and all_metrics["visible_impressions"] == 1
    assert all_metrics["ctr"] == all_metrics["ctr1"] == all_metrics["helpful_session_share"] == 1
    with psycopg.connect(dsn) as c:
        rows = c.execute("SELECT payload->>'session_id' FROM app.feed_requests").fetchall()
    assert len({r[0] for r in rows}) == 1
    health = health_check(dsn)
    assert isinstance(health["alerts"], list)
    assert "collection_stale_gt_11min" in health["alerts"]
    tick(dsn, now.astimezone(MOSCOW).replace(hour=10))
    tick(dsn, now.astimezone(MOSCOW).replace(hour=10, minute=5))
    with psycopg.connect(dsn) as c:
        assert c.execute("SELECT count(*) FROM app.quality_daily_reports").fetchone() == (1,)


def test_usage_reports_unknown_tokens_instead_of_zero(tmp_path: Path) -> None:
    from agent.usage import UsageRecord

    now = datetime.now(UTC)
    record = UsageRecord(
        stage="EXTRACT", model="unit", run_id=uuid4(), call_id=uuid4(), recorded_at=now
    )
    (tmp_path / "unit.jsonl").write_text(
        record.model_dump_json() + "\n" + record.model_dump_json() + "\n"
    )
    result = usage_summary(tmp_path, now - timedelta(seconds=1), now + timedelta(seconds=1))
    assert result["available"] is True
    groups = result["groups"]
    assert isinstance(groups, dict)
    assert groups["recommendations"] == {"calls": 1, "unknown_usage_calls": 1}
    assert usage_summary(tmp_path / "missing", now, now)["available"] is False
    naive = record.model_copy(update={"recorded_at": now.replace(tzinfo=None), "call_id": uuid4()})
    (tmp_path / "naive.jsonl").write_text(naive.model_dump_json() + "\n")
    damaged = usage_summary(tmp_path, now - timedelta(seconds=1), now + timedelta(seconds=1))
    assert damaged["available"] is True and damaged["malformed_lines"] == 1
