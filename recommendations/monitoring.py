"""Daily operator JSON report and five-minute health checks; no external messages."""

import argparse
import json
import logging
import os
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg
from pydantic import ValidationError

from agent.usage import UsageRecord
from backend.telemetry_models import FeedRequest, MeasuredEvent
from recommendations.diagnostics import pipeline_status
from recommendations.product_metrics import segmented_metrics

MOSCOW = ZoneInfo("Europe/Moscow")
logger = logging.getLogger(__name__)


def usage_summary(directory: Path | None, start: datetime, end: datetime) -> dict[str, object]:
    if directory is None or not directory.is_dir():
        return {"available": False, "reason": "usage_directory_unavailable"}
    groups: dict[str, Counter[str]] = {
        "recommendations": Counter(),
        "agent": Counter(),
        "diagnostics": Counter(),
    }
    seen = set()
    malformed = 0
    try:
        for path in directory.glob("*.jsonl"):
            # Existing append-only journals. No request/response content is read.
            for line in path.read_text().splitlines():
                try:
                    record = UsageRecord.model_validate_json(line)
                except ValidationError:
                    malformed += 1
                    continue
                if record.recorded_at.tzinfo is None:
                    malformed += 1
                    continue
                if record.call_id in seen or not start <= record.recorded_at < end:
                    continue
                seen.add(record.call_id)
                name = (
                    "recommendations"
                    if record.stage == "EXTRACT"
                    else "diagnostics"
                    if record.stage == "CHECK_API"
                    else "agent"
                )
                bucket = groups[name]
                bucket["calls"] += 1
                if record.total_tokens is None:
                    bucket["unknown_usage_calls"] += 1
                else:
                    bucket["reported_tokens"] += record.total_tokens
        return {
            "available": True,
            "groups": {k: dict(v) for k, v in groups.items()},
            "malformed_lines": malformed,
            "note": "Provider-reported totals only; missing usage is unknown. Separate offline pilots have their own usage directories.",
        }
    except OSError:
        return {"available": False, "reason": "usage_read_error"}


def daily_report(dsn: str, day: date, usage_dir: Path | None = None) -> dict[str, object]:
    start = datetime.combine(day, time.min, MOSCOW)
    end = start + timedelta(days=1)
    with psycopg.connect(dsn) as c:
        rows = c.execute(
            "SELECT payload::text FROM app.feed_requests WHERE created_at >= %s - interval '24 hours' AND created_at < %s",
            (start, end),
        ).fetchall()
        all_requests = tuple(FeedRequest.model_validate_json(r[0]) for r in rows)
        rows = c.execute(
            "SELECT payload::text FROM app.feed_events WHERE created_at >= %s AND created_at < %s",
            (start, end),
        ).fetchall()
        events = tuple(MeasuredEvent.model_validate_json(r[0]) for r in rows)
        request_ids = {r.id for r in all_requests if start <= r.created_at < end}
        runs = c.execute(
            "SELECT payload->>'state',count(*),coalesce(sum((payload->>'scored_pairs')::bigint),0),coalesce(sum((payload->>'pair_cache_hits')::bigint),0) FROM recommendations.ranking_runs WHERE created_at>=%s AND created_at<%s GROUP BY 1",
            (start, end),
        ).fetchall()
        previous = c.execute(
            "SELECT payload::text FROM app.quality_daily_reports WHERE day >= %s - 7 AND day < %s ORDER BY day",
            (day, day),
        ).fetchall()
    metrics = segmented_metrics(all_requests, events, from_time=start)
    baseline = []
    for row in previous:
        value = json.loads(row[0]).get("metrics", {}).get("all", {}).get("handler_p95_ms")
        if isinstance(value, (int, float)):
            baseline.append(value)
    overall = metrics["all"]
    alerts = []
    if overall["requests"] and overall["requests"] >= 20 and (overall["error_rate"] or 0) > 0.05:
        alerts.append("feed_error_rate_gt_5pct")
    if (
        baseline
        and overall["handler_p95_ms"] is not None
        and overall["handler_p95_ms"] > 2 * sum(baseline) / len(baseline)
    ):
        alerts.append("feed_p95_gt_twice_7day_baseline")
    return {
        "schema_version": 1,
        "day": day.isoformat(),
        "timezone": "Europe/Moscow",
        "metrics": metrics,
        "ranking_runs": [
            {"state": r[0], "count": r[1], "scored_pairs": r[2], "pair_cache_hits": r[3]}
            for r in runs
        ],
        "tokens": usage_summary(usage_dir, start, end),
        "alerts": alerts,
        "actions_for_earlier_requests_today": sum(
            e.kind != "impression" and e.request_id not in request_ids for e in events
        ),
        "limitations": "Visible-impression calendar-day cohorts; only same-day subsequent actions count toward conversion. Actions for older impressions reported separately, not assigned to new views. No causal quality claim. Latency excludes network/browser and analytics insert.",
    }


def health_check(dsn: str) -> dict[str, object]:
    status = pipeline_status(dsn)
    now = datetime.now(UTC)
    with psycopg.connect(dsn) as c:
        rows = c.execute(
            "SELECT state,count(*),min(started_at) FROM recommendations.refresh_jobs GROUP BY state"
        ).fetchall()
        last = c.execute("SELECT max(created_at) FROM recommendations.ranking_runs").fetchone()
        requests = c.execute(
            "SELECT payload::text FROM app.feed_requests WHERE created_at>=now()-interval '5 minutes'"
        ).fetchall()
    queue = {r[0]: r[1] for r in rows}
    alerts = []
    if status.collection_stale:
        alerts.append("collection_stale_gt_11min")
    if status.source_errors:
        alerts.append("source_fetch_errors")
    running = next((r[2] for r in rows if r[0] == "running"), None)
    if running and now - running > timedelta(minutes=2):
        alerts.append("ranking_lease_stalled")
    if queue.get("pending", 0) and (
        not last or last[0] is None or now - last[0] > timedelta(minutes=10)
    ):
        alerts.append("ranking_queue_not_progressing")
    from recommendations.refresh_settings import RefreshSettings

    settings = RefreshSettings.from_env()
    parsed = tuple(FeedRequest.model_validate_json(r[0]) for r in requests)
    eligible = [
        r for r in parsed if r.status == 200 and r.feed == "relevant" and settings.engine != "v3"
    ]
    hits = sum(r.ranking_version.startswith(settings.engine + ":") for r in eligible)
    return {
        "checked_at": now.isoformat(),
        "pipeline": status.model_dump(mode="json"),
        "queue": queue,
        "alerts": alerts,
        "new_ranker_requests": len(eligible),
        "served_cache_hits": hits,
        "served_cache_rate": hits / len(eligible) if eligible else None,
        "note": "Shadow mode intentionally serves v3; served_cache_rate is not computation hit rate.",
    }


def tick(dsn: str, now: datetime | None = None) -> None:
    stamp = now or datetime.now(UTC)
    health = health_check(dsn)
    with psycopg.connect(dsn) as c:
        c.execute(
            "INSERT INTO app.quality_health VALUES (%s,%s::jsonb) ON CONFLICT DO NOTHING",
            (stamp, json.dumps(health)),
        )
        c.execute("DELETE FROM app.quality_health WHERE checked_at<now()-interval '7 days'")
        c.execute("DELETE FROM app.feed_requests WHERE created_at<now()-interval '30 days'")
        c.execute(
            "DELETE FROM recommendations.ranking_runs WHERE created_at<now()-interval '30 days'"
        )
        c.execute(
            "DELETE FROM recommendations.pair_scores WHERE created_at<now()-interval '30 days'"
        )
    print(json.dumps({"quality_health": health}), flush=True)
    local = stamp.astimezone(MOSCOW)
    if local.hour < 9:
        return
    day = local.date() - timedelta(days=1)
    with psycopg.connect(dsn) as c:
        if c.execute("SELECT 1 FROM app.quality_daily_reports WHERE day=%s", (day,)).fetchone():
            return
    usage = os.environ.get("QUALITY_USAGE_DIR", "")
    report = daily_report(dsn, day, Path(usage) if usage else None)
    with psycopg.connect(dsn) as c:
        c.execute(
            "INSERT INTO app.quality_daily_reports (day,payload) VALUES (%s,%s::jsonb) ON CONFLICT DO NOTHING",
            (day, json.dumps(report)),
        )
    print(json.dumps({"quality_daily": report}), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("daily", "health"))
    parser.add_argument("--day", type=date.fromisoformat)
    parser.add_argument("--usage-dir", type=Path)
    args = parser.parse_args()
    dsn = os.environ.get("RECOMMENDATIONS_DATABASE_URL", "")
    if not dsn:
        raise ValueError("RECOMMENDATIONS_DATABASE_URL is required")
    report = (
        daily_report(
            dsn, args.day or datetime.now(MOSCOW).date() - timedelta(days=1), args.usage_dir
        )
        if args.command == "daily"
        else health_check(dsn)
    )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
