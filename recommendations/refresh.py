"""One background processor; HTTP only reads a scoped cache or serves v3."""

import logging
import math
from datetime import datetime, timedelta
from time import perf_counter
from typing import Literal, Protocol
from uuid import uuid4

import psycopg
from pydantic import TypeAdapter

from agent.contracts import AudienceRole
from recommendations.article_models import (
    ArticleRecommendationResult,
    PreparedArticle,
    RankedArticle,
)
from recommendations.article_recommendations import (
    DEFAULT_MIN_SCORE,
    ArticleRecommendationService,
    ArticleRepository,
)
from recommendations.hybrid import HybridArticleService, hybrid_candidates
from recommendations.models import CompanyRecord
from recommendations.news import digest
from recommendations.pagination import (
    SNAPSHOT_TTL,
    InvalidCursorError,
    PageSnapshot,
    load_snapshot,
    save_snapshot,
    utcnow,
)
from recommendations.refresh_models import FeedCache, RankingRun, RefreshJob
from recommendations.refresh_settings import RefreshSettings
from recommendations.reranker import LocalCrossEncoder, rerank_candidates
from recommendations.reranker_models import PairReranker, PairScoreStore
from recommendations.semantic import SemanticSearch

RANKING_LOCK = 0x414C464152414E4B
logger = logging.getLogger(__name__)


class RefreshRepository(ArticleRepository, PairScoreStore, Protocol):
    def news_revision(self) -> str: ...
    def touch_audience(self, company_id: str, role: AudienceRole, now: datetime) -> None: ...
    def active_audiences(self, since: datetime) -> tuple[tuple[str, AudienceRole], ...]: ...
    def enqueue_refresh(self, company_id: str, role: AudienceRole, revision: str) -> None: ...
    def claim_refresh(self, now: datetime) -> RefreshJob | None: ...
    def finish_refresh(
        self, job: RefreshJob, *, failed: bool = False, retry: bool = False
    ) -> None: ...
    def get_feed_cache(self, company_id: str, role: AudienceRole) -> FeedCache | None: ...
    def publish_feed_cache(self, job: RefreshJob, cache: FeedCache) -> bool: ...
    def save_ranking_run(self, run: RankingRun) -> None: ...


def input_revision(
    repository: RefreshRepository, settings: RefreshSettings, encoder_id: str, now: datetime
) -> str:
    return digest(
        "|".join(
            (
                repository.news_revision(),
                settings.version(encoder_id),
                str(int(now.timestamp()) // settings.ttl_seconds),
            )
        )
    )


def feed_key(company: CompanyRecord, role: AudienceRole, revision: str) -> str:
    return digest(
        "|".join((company.company_id, role, digest(company.profile.model_dump_json()), revision))
    )


class CachedArticleSnapshot(PageSnapshot):
    result: ArticleRecommendationResult
    profile_sha256: str


class CachedArticleService(ArticleRecommendationService):
    def __init__(
        self, repository: RefreshRepository, semantic: SemanticSearch, settings: RefreshSettings
    ) -> None:
        super().__init__(repository, semantic)
        self.refresh_repository = repository
        self.settings = settings

    def _cache(self, company: CompanyRecord, role: AudienceRole, now: datetime) -> FeedCache | None:
        repo = self.refresh_repository
        try:
            if self.settings.engine == "llm":
                # Explicit precomputation only. New articles do not invalidate a bounded
                # snapshot; profile/model changes and expiry do. HTTP never calls an LLM.
                cache = repo.get_feed_cache(company.company_id, role)
                if (
                    cache is not None
                    and cache.profile_sha256 == digest(company.profile.model_dump_json())
                    and cache.key == feed_key(company, role, cache.revision)
                    and cache.result.company_id == company.company_id
                    and cache.result.audience_role == role
                    and cache.result.embedding_model == self.semantic.encoder.model_id
                    and cache.result.ranking_version
                    == self.settings.version(self.semantic.encoder.model_id)
                    and cache.result.as_of <= now < cache.expires_at
                ):
                    return cache
                return None
            revision = input_revision(repo, self.settings, self.semantic.encoder.model_id, now)
            repo.touch_audience(company.company_id, role, now)
            cache = repo.get_feed_cache(company.company_id, role)
            if (
                cache is not None
                and cache.key == feed_key(company, role, revision)
                and cache.profile_sha256 == digest(company.profile.model_dump_json())
                and cache.revision == revision
                and cache.expires_at > now
                and cache.result.as_of <= now
                and cache.result.company_id == company.company_id
                and cache.result.audience_role == role
                and cache.result.ranking_version
                == self.settings.version(self.semantic.encoder.model_id)
                and cache.result.embedding_model == self.semantic.encoder.model_id
            ):
                return cache
            repo.enqueue_refresh(company.company_id, role, revision)
        except (ValueError, psycopg.Error) as error:
            logger.warning("recommendation_cache_unavailable error=%s", type(error).__name__)
        return None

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
            or not math.isfinite(min_score)
            or not -1 <= min_score <= 1
        ):
            raise ValueError("Invalid recommendation parameters")
        if (
            as_of is not None
            or window_days != 30
            or role is None
            or (cursor and not cursor.startswith("rec4."))
        ):
            return super().recommend_articles(
                company_id,
                role,
                as_of=as_of,
                limit=limit,
                window_days=window_days,
                min_score=min_score,
                cursor=cursor,
            )
        company = self._company(company_id)
        if cursor:
            saved, offset = load_snapshot(
                self.refresh_repository, cursor, company_id, role, CachedArticleSnapshot, "rec4"
            )
            if (
                saved.profile_sha256 != digest(company.profile.model_dump_json())
                or saved.result.ranking_version
                != self.settings.version(self.semantic.encoder.model_id)
                or saved.result.embedding_model != self.semantic.encoder.model_id
                or offset >= len(saved.result.articles)
            ):
                raise InvalidCursorError("Recommendation input version changed")
            result = saved.result
            key = cursor.rsplit(".", 1)[0]
        else:
            cache = self._cache(company, role, utcnow())
            if cache is None or not self.settings.serve_cache:
                return super().recommend_articles(
                    company_id, role, limit=limit, window_days=window_days, min_score=min_score
                )
            result, offset, key = cache.result, 0, ""
            if len(result.articles) > limit:
                key = save_snapshot(
                    self.refresh_repository,
                    CachedArticleSnapshot(
                        company_id=company_id,
                        audience_role=role,
                        expires_at=utcnow() + SNAPSHOT_TTL,
                        result=result,
                        profile_sha256=cache.profile_sha256,
                    ),
                    "rec4",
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
        if as_of is None and role is not None:
            cache = self._cache(self._company(company_id), role, utcnow())
            if cache is not None and self.settings.serve_cache:
                ranked = next((r for r in cache.result.articles if r.source_id == source_id), None)
                if ranked is None:
                    raise KeyError("Article is not in the current company candidate pool")
                return self.repository.get_card(source_id), ranked
        return super().get_recommended_article(
            company_id, source_id, role, as_of=as_of, min_score=min_score
        )


class RefreshProcessor:
    def __init__(
        self,
        repository: RefreshRepository,
        search: SemanticSearch,
        settings: RefreshSettings,
        model: PairReranker | None = None,
    ) -> None:
        self.repository, self.search, self.settings, self.model = (
            repository,
            search,
            settings,
            model,
        )

    def enqueue_active(self, now: datetime) -> None:
        if self.settings.engine in {"v3", "llm"}:
            return
        revision = input_revision(self.repository, self.settings, self.search.encoder.model_id, now)
        for company_id, role in self.repository.active_audiences(now - timedelta(hours=24)):
            self.repository.enqueue_refresh(company_id, role, revision)

    def run_one(self, dsn: str) -> bool:
        if self.settings.engine in {"v3", "llm"}:
            return False
        with psycopg.connect(dsn, autocommit=True) as connection:
            acquired = connection.execute(
                "SELECT pg_try_advisory_lock(%s)", (RANKING_LOCK,)
            ).fetchone()
            if not acquired or not acquired[0]:
                return False
            try:
                job = self.repository.claim_refresh(utcnow())
                if job is None:
                    return False
                self.process_job(job)
                return True
            finally:
                connection.execute("SELECT pg_advisory_unlock(%s)", (RANKING_LOCK,))

    def process_job(self, job: RefreshJob) -> None:
        started, stamp = perf_counter(), utcnow()
        state: Literal["completed", "failed", "stale"] = "completed"
        error: str | None = None
        count = selected = scored = hits = 0
        try:
            revision = input_revision(
                self.repository, self.settings, self.search.encoder.model_id, stamp
            )
            company = self.repository.get_company(job.company_id)
            if company.ambiguous:
                raise ValueError("Ambiguous company profile")
            profile_hash = digest(company.profile.model_dump_json())
            if job.revision != revision:
                self.repository.enqueue_refresh(job.company_id, job.role, revision)
                self.repository.finish_refresh(job, retry=True)
                state = "stale"
            else:
                items = self.repository.list_cards()
                if self.settings.engine == "cross_encoder":
                    if self.model is None:
                        self.model = LocalCrossEncoder(self.settings.reranker_dir)
                    candidates = hybrid_candidates(company, items, self.search, stamp, 30)
                    reranked = rerank_candidates(
                        company,
                        job.role,
                        candidates,
                        items,
                        self.model,
                        self.repository,
                        min_company_score=self.settings.min_company_score,
                    )
                    articles = reranked.articles
                    count, scored, hits = (
                        reranked.candidates,
                        reranked.scored_pairs,
                        reranked.cache_hits,
                    )
                else:
                    articles = HybridArticleService(self.repository, self.search)._rank(
                        company, job.role, items, stamp, 30, -1
                    )
                    count = len(articles)
                selected = len(articles)
                latest = input_revision(
                    self.repository, self.settings, self.search.encoder.model_id, utcnow()
                )
                if (
                    latest != revision
                    or digest(self.repository.get_company(job.company_id).profile.model_dump_json())
                    != profile_hash
                ):
                    self.repository.enqueue_refresh(job.company_id, job.role, latest)
                    self.repository.finish_refresh(job, retry=True)
                    state = "stale"
                else:
                    result = ArticleRecommendationResult(
                        company_id=job.company_id,
                        audience_role=job.role,
                        as_of=stamp,
                        ranking_version=self.settings.version(self.search.encoder.model_id),
                        embedding_model=self.search.encoder.model_id,
                        min_score=-1,
                        articles=articles,
                    )
                    cache = FeedCache(
                        key=feed_key(company, job.role, revision),
                        profile_sha256=profile_hash,
                        revision=revision,
                        expires_at=stamp + timedelta(seconds=self.settings.ttl_seconds),
                        result=result,
                    )
                    if not self.repository.publish_feed_cache(job, cache):
                        state = "stale"
                    self.repository.finish_refresh(job, retry=state == "stale")
        except Exception as failure:
            state, error = "failed", type(failure).__name__
            self.repository.finish_refresh(job, failed=True)
            logger.warning(
                "recommendation_refresh_failed company=%s role=%s error=%s",
                job.company_id,
                job.role,
                error,
            )
        self.repository.save_ranking_run(
            RankingRun(
                run_id=str(uuid4()),
                started_at=stamp,
                company_id=job.company_id,
                role=job.role,
                state=state,
                engine_version=self.settings.version(self.search.encoder.model_id),
                elapsed_ms=round((perf_counter() - started) * 1000),
                candidates=count,
                selected=selected,
                scored_pairs=scored,
                pair_cache_hits=hits,
                error_code=error,
                model_id=self.model.model_id if self.model else None,
                company_cutoff=self.settings.min_company_score,
            )
        )
