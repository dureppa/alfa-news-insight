"""Application-facing functions; the caller supplies an authorized company ID."""

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import TypeAdapter

from agent.contracts import AgentContext, AudienceRole, CompanyProfile, EventContext
from recommendations.models import (
    CompanyRecord,
    RankedEvent,
    RecommendationResult,
    SemanticEvidence,
    SourceRecord,
    StoredEvent,
)
from recommendations.pagination import (
    SNAPSHOT_TTL,
    InvalidCursorError,
    PageSnapshot,
    load_snapshot,
    save_snapshot,
    utcnow,
)
from recommendations.rules import RULES_VERSION, match_rules
from recommendations.semantic import SemanticSearch
from recommendations.storage import Repository

ROLE_ADAPTER = TypeAdapter[AudienceRole | None](AudienceRole | None)


class RecommendationSnapshot(PageSnapshot):
    result: RecommendationResult
    window_days: int


def check_time(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("as_of must include a timezone")
    return value.astimezone(UTC)


class AmbiguousProfileError(ValueError):
    """Several conflicting rows use the same company identifier."""


class RecommendationService:
    def __init__(self, repository: Repository, semantic: SemanticSearch | None = None) -> None:
        self.repository = repository
        self.semantic = semantic

    def _company(self, company_id: str) -> CompanyRecord:
        company = self.repository.get_company(company_id)
        if company.ambiguous:
            raise AmbiguousProfileError(f"Ambiguous company profile: {company_id}")
        return company

    def get_company_profile(self, company_id: str) -> CompanyProfile:
        return self._company(company_id).profile

    def get_source(self, source_id: str) -> SourceRecord:
        return self.repository.get_source(source_id)

    def get_event(self, event_id: str, *, as_of: datetime | None = None) -> EventContext:
        return self.repository.get_event(event_id, check_time(as_of or datetime.now(UTC))).context

    def recommend_events(
        self,
        company_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
        limit: int = 10,
        window_days: int = 30,
        ranking: Literal["rules", "hybrid"] = "rules",
    ) -> RecommendationResult:
        """Bounded read for existing agent/evaluation callers; no snapshot writes."""
        role = ROLE_ADAPTER.validate_python(role)
        _validate_selection(limit, window_days, ranking)
        return self._rank_result(
            company_id, role, as_of=as_of, limit=limit, window_days=window_days, ranking=ranking
        )

    def recommend_event_page(
        self,
        company_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
        limit: int = 10,
        window_days: int = 30,
        ranking: Literal["rules", "hybrid"] = "rules",
        cursor: str | None = None,
    ) -> RecommendationResult:
        """Start or continue a persistent feed without truncating the candidate pool."""
        role = ROLE_ADAPTER.validate_python(role)
        _validate_selection(limit, window_days, ranking)
        if cursor:
            snapshot, offset = load_snapshot(
                self.repository, cursor, company_id, role, RecommendationSnapshot, "rec1"
            )
            result = snapshot.result
            if (
                offset >= len(result.events)
                or snapshot.window_days != window_days
                or result.ranking_version != _ranking_version(ranking)
                or (as_of is not None and check_time(as_of) != result.as_of)
            ):
                raise InvalidCursorError("Page parameters changed or offset is invalid")
            return _page(result, cursor.rsplit(".", 1)[0], offset, limit)
        result = self._rank_result(
            company_id, role, as_of=as_of, limit=None, window_days=window_days, ranking=ranking
        )
        key = ""
        if len(result.events) > limit:
            key = save_snapshot(
                self.repository,
                RecommendationSnapshot(
                    company_id=company_id,
                    audience_role=role,
                    expires_at=utcnow() + SNAPSHOT_TTL,
                    result=result,
                    window_days=window_days,
                ),
                "rec1",
            )
        return _page(result, key, 0, limit)

    def _rank_result(
        self,
        company_id: str,
        role: AudienceRole | None,
        *,
        as_of: datetime | None,
        limit: int | None,
        window_days: int,
        ranking: Literal["rules", "hybrid"],
    ) -> RecommendationResult:
        now = check_time(as_of or datetime.now(UTC))
        company = self._company(company_id)
        events = self.repository.list_events(now - timedelta(days=window_days), now)
        scores: dict[str, SemanticEvidence] | None = None
        if ranking == "hybrid":
            if self.semantic is None:
                raise ValueError("Hybrid ranking requires a local encoder")
            # Eligibility is decided before semantic scoring; no top-K truncation can hide a match.
            applicable = tuple(event for event in events if match_rules(company, event, role)[2])
            scores = self.semantic.score_events(company, role, applicable)
        return RecommendationResult(
            company_id=company_id,
            audience_role=role,
            as_of=now,
            rules_version=RULES_VERSION,
            events=rank_events(
                company,
                events,
                role,
                as_of=now,
                limit=limit,
                window_days=window_days,
                semantic_scores=scores,
            ),
            ranking_version=_ranking_version(ranking),
            embedding_model=self.semantic.encoder.model_id
            if ranking == "hybrid" and self.semantic
            else None,
        )

    def recommend_event(
        self,
        company_id: str,
        event_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
        window_days: int = 30,
    ) -> RankedEvent | None:
        """Check a direct event link without restricting it to the first page."""
        role = ROLE_ADAPTER.validate_python(role)
        now = check_time(as_of or datetime.now(UTC))
        if type(window_days) is not int or not 1 <= window_days <= 365:
            raise ValueError("window_days must be 1..365")
        company = self._company(company_id)
        event = self.repository.get_event(event_id, now)
        ranked = rank_events(company, (event,), role, as_of=now, window_days=window_days)
        return ranked[0] if ranked else None

    def build_agent_context(
        self,
        company_id: str,
        event_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
    ) -> AgentContext:
        role = ROLE_ADAPTER.validate_python(role)
        company = self._company(company_id)
        event = self.repository.get_event(event_id, check_time(as_of or datetime.now(UTC)))
        _, _, reasons, role_reasons = match_rules(company, event, role)
        if not reasons:
            raise ValueError("Event is not relevant to known company facts")
        return AgentContext(
            company=company.profile,
            event=event.context,
            audience_role=role,
            relevance_reasons=tuple(reason.text for reason in (*reasons, *role_reasons)),
        )


def _ranking_version(ranking: str) -> str:
    return "hybrid-e5-v1" if ranking == "hybrid" else "rules-v1"


def _validate_selection(limit: int, window_days: int, ranking: str) -> None:
    if (
        type(limit) is not int
        or type(window_days) is not int
        or not 1 <= limit <= 100
        or not 1 <= window_days <= 365
    ):
        raise ValueError("limit must be 1..100 and window_days must be 1..365")
    if ranking not in {"rules", "hybrid"}:
        raise ValueError("Unknown ranking mode")


def _page(result: RecommendationResult, key: str, offset: int, limit: int) -> RecommendationResult:
    end = offset + limit
    return result.model_copy(
        update={
            "events": result.events[offset:end],
            "next_cursor": f"{key}.{end}" if end < len(result.events) else None,
        }
    )


def rank_events(
    company: CompanyRecord,
    events: tuple[StoredEvent, ...],
    role: AudienceRole | None,
    *,
    as_of: datetime,
    limit: int | None = 10,
    window_days: int = 30,
    semantic_scores: Mapping[str, SemanticEvidence] | None = None,
) -> tuple[RankedEvent, ...]:
    """Use the same ordering for the application and a frozen evaluation corpus."""
    candidates: list[tuple[tuple[int, int, int, float, float, str], RankedEvent]] = []
    for event in events:
        if (
            event.published_at is None
            or not as_of - timedelta(days=window_days) <= event.published_at <= as_of
        ):
            continue
        strength, priority, reasons, role_reasons = match_rules(company, event, role)
        if not reasons:
            continue
        semantic = semantic_scores[event.event_id] if semantic_scores is not None else None
        candidate = RankedEvent(
            event_id=event.event_id,
            rank=1,
            company_relevance=strength,
            role_priority=priority,
            company_reasons=reasons,
            role_reasons=role_reasons,
            semantic=semantic,
        )
        key = (
            -strength,
            -priority,
            -len({reason.rule_id for reason in reasons}),
            -semantic.score if semantic else 0.0,
            -event.published_at.timestamp(),
            event.event_id,
        )
        candidates.append((key, candidate))
    candidates.sort(key=lambda item: item[0])
    return tuple(
        candidate.model_copy(update={"rank": rank})
        for rank, (_, candidate) in enumerate(candidates[:limit], start=1)
    )
