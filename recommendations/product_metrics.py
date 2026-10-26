"""Visible exposure denominators, attribution and daily quality diagnostics."""

from collections import Counter
from datetime import datetime
from statistics import mean
from uuid import UUID

from backend.telemetry_models import FeedRequest, MeasuredEvent

type Metric = float | int | None


def ratio(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def product_metrics(
    requests: tuple[FeedRequest, ...],
    events: tuple[MeasuredEvent, ...],
    *,
    from_time: datetime | None = None,
) -> dict[str, Metric]:
    by_id = {r.id: r for r in requests}
    cards = {(r.id, c.card_id): c for r in requests for c in r.cards}
    ordered = sorted(events, key=lambda e: (e.created_at, str(e.id)))
    # Each request/card is at most one view even if the browser retries with a new UUID.
    impressions = {
        (e.request_id, e.card_id): e
        for e in ordered
        if e.kind == "impression" and (e.request_id, e.card_id) in cards
    }
    attributed = []
    for event in ordered:
        key = (event.request_id, event.card_id)
        if key in impressions and impressions[key].created_at <= event.created_at:
            attributed.append(event)
    opens = {(e.request_id, e.card_id) for e in attributed if e.kind == "open"}
    first = {k for k in impressions if cards[k].position == 1}
    votes: dict[tuple[str, str], MeasuredEvent] = {}
    saves: dict[tuple[str, str], MeasuredEvent] = {}
    for e in attributed:
        c = cards[e.request_id, e.card_id]
        owner = by_id[e.request_id].owner
        if e.kind in {"useful", "not_useful"}:
            votes[owner, c.source_id] = e
        if e.kind in {"save", "unsave"}:
            saves[owner, c.source_id] = e
    voted = {(e.request_id, e.card_id) for e in votes.values()}
    positive = tuple(e for e in votes.values() if e.kind == "useful")
    retained = tuple(e for e in saves.values() if e.kind == "save")
    sessions = {by_id[k[0]].session_id for k in impressions}
    helpful = {by_id[e.request_id].session_id for e in (*positive, *retained)}
    measured_requests = tuple(r for r in requests if from_time is None or r.created_at >= from_time)
    successful = tuple(r for r in measured_requests if r.status == 200)
    failures = sum(r.status >= 500 for r in measured_requests)
    latencies = sorted(r.elapsed_ms for r in successful)

    def percentile(p: float) -> float | None:
        import math

        return latencies[max(0, math.ceil(len(latencies) * p) - 1)] if latencies else None

    return {
        "requests": len(measured_requests),
        "successful_requests": len(successful),
        "server_errors": failures,
        "error_rate": ratio(failures, len(measured_requests)),
        "empty_first_pages": sum(r.first_page and not r.cards for r in successful),
        "first_pages": sum(r.first_page for r in successful),
        "empty_rate": ratio(
            sum(r.first_page and not r.cards for r in successful),
            sum(r.first_page for r in successful),
        ),
        "visible_impressions": len(impressions),
        "opens_after_impression": len(opens),
        "ctr": ratio(len(opens), len(impressions)),
        "position1_impressions": len(first),
        "position1_opens": len(first & opens),
        "ctr1": ratio(len(first & opens), len(first)),
        "votes": len(votes),
        "useful_votes": len(positive),
        "useful_vote_share": ratio(len(positive), len(votes)),
        "voted_impressions": len(voted),
        "vote_coverage": ratio(len(voted), len(impressions)),
        "saved_cards": len(retained),
        "sessions_with_impressions": len(sessions),
        "helpful_sessions": len(helpful),
        "helpful_session_share": ratio(len(helpful), len(sessions)),
        "unattributed_actions": sum(e.kind != "impression" for e in ordered)
        - sum(e.kind != "impression" for e in attributed),
        "handler_p50_ms": percentile(0.5),
        "handler_p95_ms": percentile(0.95),
        "mean_cards_first_page": mean(len(r.cards) for r in successful if r.first_page)
        if any(r.first_page for r in successful)
        else None,
    }


def segmented_metrics(
    requests: tuple[FeedRequest, ...],
    events: tuple[MeasuredEvent, ...],
    *,
    from_time: datetime | None = None,
) -> dict[str, dict[str, Metric]]:
    result = {"all": product_metrics(requests, events, from_time=from_time)}
    groups = Counter((r.feed, r.role, r.ranking_version) for r in requests)
    for feed, role, version in sorted(groups):
        group = tuple(
            r for r in requests if (r.feed, r.role, r.ranking_version) == (feed, role, version)
        )
        ids: set[UUID] = {r.id for r in group}
        result[f"{feed}|{role}|{version}"] = product_metrics(
            group, tuple(e for e in events if e.request_id in ids), from_time=from_time
        )
    return result
