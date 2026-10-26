"""Local article candidates. A similarity score does not establish business impact."""

import math
import os
import re
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Protocol
from zoneinfo import ZoneInfo

from pydantic import TypeAdapter

from agent.contracts import AgentContext, AudienceRole, EventContext, SourceFragment
from recommendations.article_filters import FILTER_VERSION, facet_strength
from recommendations.article_models import (
    ArticleQuery,
    ArticleRecommendationResult,
    PreparedArticle,
    RankedArticle,
)
from recommendations.article_ordering import order_articles
from recommendations.encoder import LocalE5Encoder
from recommendations.impact import assess_company_article
from recommendations.models import CompanyRecord
from recommendations.news import digest
from recommendations.pagination import (
    SNAPSHOT_TTL,
    InvalidCursorError,
    PageSnapshot,
    SnapshotStore,
    load_snapshot,
    save_snapshot,
    utcnow,
)
from recommendations.pdf_news import evidence_location
from recommendations.preview import PREPARATION_VERSION
from recommendations.semantic import SemanticHit, SemanticSearch, VectorCache
from recommendations.service import AmbiguousProfileError, check_time
from recommendations.storage import PostgresRepository

ARTICLE_RANKING_VERSION = "article-e5-facts-role-v3:" + FILTER_VERSION
DEFAULT_MIN_SCORE = 0.80  # An initial retrieval cutoff, not a calibrated probability.
ROLE_PATTERNS: dict[AudienceRole, str] = {
    "finance": r"ставк|кредит|депозит|ликвид|курс|налог|финанс|расч[её]т|платеж|зарплат|мрот|ндфл|эквайр|кассов",
    "management": r"спрос|инвестиц|производств|рынок|развити|выручк|поддержк|проект",
    "risk": r"огранич|запрет|санкц|требован|пошлин|сбой|регулир|штраф",
}


class ArticleRepository(SnapshotStore, VectorCache, Protocol):
    def get_company(self, company_id: str) -> CompanyRecord: ...
    def list_cards(self) -> tuple[PreparedArticle, ...]: ...
    def get_card(self, source_id: str) -> PreparedArticle: ...


class ArticleSnapshot(PageSnapshot):
    result: ArticleRecommendationResult
    window_days: int
    company_version: str | None = None


def article_queries(company: CompanyRecord) -> tuple[ArticleQuery, ...]:
    result: list[ArticleQuery] = []

    def add(text: str, label: str, explanation: str, fields: tuple[str, ...]) -> None:
        ids = tuple(
            f.id
            for f in company.profile.facts
            if any(f.id.endswith(":" + field) for field in fields)
        )
        if ids:
            result.append(
                ArticleQuery(
                    text="query: " + text,
                    label=label,
                    explanation=explanation,
                    company_fact_ids=ids,
                )
            )

    activity = next(
        (
            f.text.partition(": ")[2]
            for f in company.profile.facts
            if f.id.endswith(":MAINOKVED_NAME")
        ),
        "",
    )
    if activity:
        add(
            f"Новости о спросе, издержках, инвестициях, поддержке и регулировании деятельности: {activity}.",
            "деятельность компании",
            "Материал близок к теме основного вида деятельности компании по ОКВЭД.",
            ("MAINOKVED_CODE", "MAINOKVED_NAME"),
        )
        add(
            f"Изменения налоговых правил, страховых взносов и кассовых требований для бизнеса: {activity}.",
            "условия бизнеса",
            "Известен вид деятельности; материал об условиях ведения бизнеса. Налоговый режим и применимость конкретной меры требуют проверки.",
            ("MAINOKVED_CODE", "MAINOKVED_NAME"),
        )
    for field, text, label, explanation in (
        (
            "CL_PRODUCT_ZPP_MARK",
            "Изменения МРОТ, НДФЛ, страховых взносов и правил выплаты заработной платы работодателями.",
            "зарплатные расходы",
            "В банковском наборе отмечен зарплатный продукт; материал касается расходов на персонал. Уровень зарплат и конкретный эффект неизвестны.",
        ),
        (
            "CL_PRODUCT_RKO_MARK",
            "Изменения расчетно-кассового обслуживания предприятий, эквайринга, тарифов СБП и платежей для бизнеса.",
            "расчеты бизнеса",
            "В банковском наборе отмечено РКО; материал касается расчетов бизнеса. Используемые платежные сервисы и тарифы требуют проверки.",
        ),
        (
            "CL_PRODUCT_GAR_MARK",
            "Изменения условий банковских и независимых гарантий для предприятий.",
            "гарантии",
            "В банковском наборе отмечена гарантия; условия конкретного обязательства неизвестны.",
        ),
        (
            "FACTORING_MARK",
            "Изменения условий факторинга и финансирования дебиторской задолженности предприятий.",
            "факторинг",
            "В банковском наборе отмечен факторинг; применимость условий требует проверки.",
        ),
    ):
        if company.flags.get(field) is True:
            add(text, label, explanation, (field,))
    if (
        company.flags.get("CL_PRODUCT_LOA_MARK") is True
        or company.flags.get("CL_PRODUCT_LEA_MARK") is True
    ):
        fields = tuple(
            f
            for f in ("CL_PRODUCT_LOA_MARK", "CL_PRODUCT_LEA_MARK")
            if company.flags.get(f) is True
        )
        add(
            "Изменение ключевой ставки Банка России, стоимости кредитования и лизинга для бизнеса.",
            "финансирование",
            "В банковском наборе отмечен кредитный или лизинговый продукт; материал близок к теме финансирования.",
            fields,
        )
    if company.flags.get("CL_PRODUCT_DEP_MARK") is True:
        add(
            "Процентные ставки по депозитам юридических лиц и размещение свободных денежных средств предприятий.",
            "размещение средств",
            "В банковском наборе отмечен депозитный продукт; материал близок к теме размещения средств.",
            ("CL_PRODUCT_DEP_MARK",),
        )
    if company.flags.get("FTS_FLAG") is True:
        add(
            "Изменения валютных курсов, курса рубля, доллара и юаня для внешней торговли.",
            "валютные условия",
            "Есть непротиворечивые сведения ФТС; валютные условия могут быть темой для проверки.",
            ("FTS_FLAG",),
        )
        if company.countries:
            add(
                "Внешнеторговые ограничения, пошлины и условия торговли со странами: "
                + ", ".join(company.countries),
                "внешняя торговля",
                "Материал близок к теме торговли со странами из сведений ФТС; направление операций неизвестно.",
                ("FTS_FLAG", "FTS_COUNTRY_NAME", "MAINOKVED_CODE", "MAINOKVED_NAME"),
            )
    return tuple(result)


def current_articles(
    items: tuple[PreparedArticle, ...], now: datetime, days: int, model: str
) -> tuple[PreparedArticle, ...]:
    latest: dict[str, PreparedArticle] = {}
    for item in items:
        source = item.article.source
        if (
            item.card.embedding_model != model
            or item.card.preparation_version != PREPARATION_VERSION
        ):
            continue
        when = source.published_at
        if when is None or not now - timedelta(days=days) <= when <= now:
            continue
        key = source.url or source.source_id
        previous = latest.get(key)
        stamp = source.fetched_at or when
        if previous is None or (stamp, source.source_id) > (
            previous.article.source.fetched_at or previous.article.source.published_at or now,
            previous.article.source.source_id,
        ):
            latest[key] = item
    # Identical headlines/text from mirrors do not occupy several feed positions.
    unique: dict[str, PreparedArticle] = {}
    titles: set[str] = set()
    for item in sorted(latest.values(), key=lambda value: value.article.source.source_id):
        title = " ".join(item.article.source.title.casefold().split())
        if title not in titles:
            unique.setdefault(item.article.content_sha256, item)
            titles.add(title)
    return tuple(unique.values())


class ArticleRecommendationService:
    ranking_version = ARTICLE_RANKING_VERSION

    def _minimum_score(self, requested: float) -> float:
        return requested

    def __init__(self, repository: ArticleRepository, semantic: SemanticSearch) -> None:
        self.repository = repository
        self.semantic = semantic

    def _company(self, company_id: str) -> CompanyRecord:
        record = self.repository.get_company(company_id)
        if record.ambiguous:
            raise AmbiguousProfileError("Ambiguous company profile")
        return record

    def _rank(
        self,
        company: CompanyRecord,
        role: AudienceRole | None,
        items: tuple[PreparedArticle, ...],
        now: datetime,
        days: int,
        min_score: float,
    ) -> tuple[RankedArticle, ...]:
        queries = article_queries(company)
        if not queries:
            return ()
        selected = current_articles(items, now, days, self.semantic.encoder.model_id)
        by_id = {item.article.source.source_id: item for item in selected}
        query_info = {query.text: query for query in queries}
        strengths = {
            (query.text, item.article.source.source_id): facet_strength(
                company,
                query,
                item.article.source.text,
                focus=item.article.source.title + " " + item.card.preview,
            )
            for query in queries
            for item in selected
        }
        hits = tuple(
            hit
            for query in queries
            for hit in self.semantic.search(
                company,
                role,
                tuple(
                    (
                        item.article.source.source_id,
                        (
                            *(
                                (item.article.source.title,)
                                if item.article.source.title in item.article.source.text
                                else ()
                            ),
                            item.article.source.text,
                        ),
                    )
                    for item in selected
                    if strengths[query.text, item.article.source.source_id] > 0
                ),
                queries=(query.text,),
            )
        )
        best: dict[str, SemanticHit] = {}
        matched: dict[str, set[str]] = {}
        for hit in hits:
            if hit.evidence.score < min_score:
                continue
            query_text = hit.evidence.query_text or ""
            matched.setdefault(hit.document_id, set()).add(query_info[query_text].label)
            previous = best.get(hit.document_id)
            if previous is None or (strengths[query_text, hit.document_id], hit.evidence.score) > (
                strengths[previous.evidence.query_text or "", hit.document_id],
                previous.evidence.score,
            ):
                best[hit.document_id] = hit
        candidates: list[tuple[tuple[int, int, int, int, float, float, str], RankedArticle]] = []
        for hit in best.values():
            if hit.evidence.score < min_score:
                continue
            item = by_id[hit.document_id]
            query = query_info[hit.evidence.query_text or ""]
            priority = (
                0
                if role is None
                else 3
                if re.search(
                    ROLE_PATTERNS[role],
                    item.article.source.title + " " + item.card.preview,
                    re.IGNORECASE,
                )
                else 1
            )
            reason = (
                None
                if role is None
                else f"Приоритет аудитории {role}: {priority}/3 по формулировкам источника; это не доказательство влияния на компанию."
            )
            ranked = RankedArticle(
                source_id=hit.document_id,
                rank=0,
                semantic=hit.evidence,
                company_reason=query.explanation,
                company_fact_ids=tuple(
                    sorted(
                        {
                            fact_id
                            for matched_query in queries
                            if matched_query.label in matched[hit.document_id]
                            for fact_id in matched_query.company_fact_ids
                        }
                    )
                ),
                role_priority=priority,
                role_reason=reason,
                connection_strength=strengths[query.text, hit.document_id],
                matched_facets=tuple(sorted(matched[hit.document_id])),
            )
            published = item.article.source.published_at
            assert published is not None
            # Role only changes order within a 0.05 similarity band after the cutoff.
            key = (
                -ranked.connection_strength,
                -math.floor(hit.evidence.score * 20),
                -priority,
                -len(ranked.matched_facets),
                -hit.evidence.score,
                -published.timestamp(),
                hit.document_id,
            )
            candidates.append((key, ranked))
        candidates.sort(key=lambda item: item[0])
        return tuple(
            item.model_copy(update={"rank": index})
            for index, item in enumerate(
                order_articles(tuple(item for _, item in candidates), by_id), 1
            )
        )

    def recommend_articles(
        self,
        company_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
        limit: int = 10,
        window_days: int = 30,
        min_score: float = DEFAULT_MIN_SCORE,
        cursor: str | None = None,
    ) -> ArticleRecommendationResult:
        role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(role)
        if (
            type(limit) is not int
            or not 1 <= limit <= 100
            or type(window_days) is not int
            or not 1 <= window_days <= 365
            or not math.isfinite(min_score)
            or not -1 <= min_score <= 1
        ):
            raise ValueError("Invalid article recommendation parameters")
        min_score = self._minimum_score(min_score)
        if cursor:
            saved, offset = load_snapshot(
                self.repository, cursor, company_id, role, ArticleSnapshot, "art1"
            )
            result = saved.result
            if (
                offset >= len(result.articles)
                or saved.window_days != window_days
                or result.min_score != min_score
                or result.embedding_model != self.semantic.encoder.model_id
                or result.ranking_version != self.ranking_version
                or saved.company_version != self._company(company_id).source.source_id
                or (as_of is not None and check_time(as_of) != result.as_of)
            ):
                raise InvalidCursorError("Article feed parameters changed")
            key = cursor.rsplit(".", 1)[0]
        else:
            now = check_time(as_of or datetime.now(UTC))
            result = ArticleRecommendationResult(
                company_id=company_id,
                audience_role=role,
                as_of=now,
                ranking_version=self.ranking_version,
                embedding_model=self.semantic.encoder.model_id,
                min_score=min_score,
                articles=self._rank(
                    self._company(company_id),
                    role,
                    self.repository.list_cards(),
                    now,
                    window_days,
                    min_score,
                ),
            )
            offset = 0
            key = ""
            if len(result.articles) > limit:
                key = save_snapshot(
                    self.repository,
                    ArticleSnapshot(
                        company_id=company_id,
                        audience_role=role,
                        expires_at=utcnow() + SNAPSHOT_TTL,
                        result=result,
                        window_days=window_days,
                        company_version=self._company(company_id).source.source_id,
                    ),
                    "art1",
                )
        end = offset + limit
        return result.model_copy(
            update={
                "articles": result.articles[offset:end],
                "next_cursor": f"{key}.{end}" if end < len(result.articles) else None,
            }
        )

    def get_recommended_article(
        self,
        company_id: str,
        source_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
        min_score: float = DEFAULT_MIN_SCORE,
    ) -> tuple[PreparedArticle, RankedArticle]:
        role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(role)
        now = check_time(as_of or datetime.now(UTC))
        item = self.repository.get_card(source_id)
        ranked = self._rank(self._company(company_id), role, (item,), now, 30, min_score)
        if not ranked:
            raise KeyError("Article is not a current candidate for this company")
        return item, ranked[0]

    def build_agent_context(
        self,
        company_id: str,
        source_id: str,
        role: AudienceRole | None = None,
        *,
        as_of: datetime | None = None,
        min_score: float = DEFAULT_MIN_SCORE,
    ) -> AgentContext:
        item, ranked = self.get_recommended_article(
            company_id, source_id, role, as_of=as_of, min_score=min_score
        )
        source = item.article.source
        company = self._company(company_id)
        assessment = assess_company_article(company.profile, source)
        quotes = tuple(
            dict.fromkeys(
                (
                    source.text[item.card.excerpt_start : item.card.excerpt_end],
                    ranked.semantic.matched_text,
                    *ranked.applicability_evidence,
                    *(effect.evidence.quote for effect in assessment.effects),
                )
            )
        )
        facts = []
        for quote in quotes:
            if quote not in source.text:
                raise ValueError("Candidate evidence is absent from source")
            page, warnings = evidence_location(source, quote)
            facts.append(
                SourceFragment(
                    id=source_id + ":articlefact:" + digest(quote),
                    source_id=source_id,
                    kind="event_fact",
                    text=quote,
                    page=page,
                    quality_warnings=warnings,
                    published_at=source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date()
                    if source.published_at
                    else None,
                )
            )
        return AgentContext(
            company=company.profile,
            event=EventContext(
                event_id=source_id,
                facts=tuple(facts),
                published_at=source.published_at.astimezone(ZoneInfo("Europe/Moscow")).date()
                if source.published_at
                else None,
            ),
            audience_role=role,
            relevance_reasons=(
                "Кандидат отобран по известным признакам компании. Тематическое совпадение само по себе не подтверждает персональный эффект.",
                ranked.company_reason,
                *(
                    ("Предварительный условный механизм по правилам: " + assessment.reason,)
                    if assessment.effects
                    else ()
                ),
                *((ranked.role_reason,) if ranked.role_reason else ()),
            ),
        )


@lru_cache(maxsize=4)
def article_service(dsn: str, model_directory: str) -> ArticleRecommendationService:
    repo = PostgresRepository(dsn)
    if os.environ.get("NEWS_ARTICLE_RANKING", "v3") != "v3":
        from recommendations.refresh import CachedArticleService
        from recommendations.refresh_settings import RefreshSettings

        return CachedArticleService(
            repo,
            SemanticSearch(LocalE5Encoder(Path(model_directory)), repo),
            RefreshSettings.from_env(),
        )
    return ArticleRecommendationService(
        repo, SemanticSearch(LocalE5Encoder(Path(model_directory)), repo)
    )
