"""Frozen article judgments, evaluated independently of model-generated event IDs."""

import json
from datetime import datetime, timedelta
from time import perf_counter
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, model_validator

from agent.contracts import AgentModel, AudienceRole, NonBlank
from recommendations.evidence import EVIDENCE_VERSION
from recommendations.extraction import PROMPT_VERSION, materialize, validate_events
from recommendations.models import Article, Coverage, RateKind, StoredEvent, Topic
from recommendations.news import NewsCollector, canonical_url, digest, parse_article
from recommendations.service import rank_events
from recommendations.storage import Repository, merge_events


class EventExpectation(AgentModel):
    topic: Topic
    status: Literal["occurred", "announced", "forecast"]
    scope: Literal["retail", "business", "general"]
    coverage: Coverage
    rate_kind: RateKind | None = None
    anchor: NonBlank | None = None

    def matches(self, event: StoredEvent) -> bool:
        details = event.details
        return (
            details.topic,
            details.status,
            details.scope,
            details.coverage,
            details.rate_kind,
        ) == (self.topic, self.status, self.scope, self.coverage, self.rate_kind) and (
            self.anchor is None or any(self.anchor in fact.text for fact in event.context.facts)
        )


class JudgedArticle(AgentModel):
    key: NonBlank
    url: NonBlank
    title: NonBlank
    content_sha256: NonBlank
    published_at: AwareDatetime
    split: Literal["development", "holdout"] = "holdout"
    expected_events: tuple[EventExpectation, ...] = ()
    exhaustive_events: bool = True
    note: NonBlank


Grade = Annotated[int, Field(ge=0, le=3, strict=True)]


class AudienceGrades(AgentModel):
    management: Grade
    finance: Grade
    risk: Grade

    def for_role(self, role: AudienceRole) -> int:
        return {"management": self.management, "finance": self.finance, "risk": self.risk}[role]


class CompanyArticleJudgment(AgentModel):
    company_id: NonBlank
    article_key: NonBlank
    relevant: bool
    reason: NonBlank
    audience_grades: AudienceGrades | None = None

    @model_validator(mode="after")
    def consistent_grades(self) -> "CompanyArticleJudgment":
        if self.audience_grades is not None:
            grades = (
                self.audience_grades.management,
                self.audience_grades.finance,
                self.audience_grades.risk,
            )
            if any((grade > 0) != self.relevant for grade in grades):
                raise ValueError("Role changes priority, never company applicability")
        return self


class Benchmark(AgentModel):
    version: NonBlank
    company_snapshot: NonBlank
    annotated_at: AwareDatetime
    annotation_note: NonBlank
    as_of: AwareDatetime
    articles: tuple[JudgedArticle, ...]
    cases: tuple[CompanyArticleJudgment, ...]
    evaluation_scope: Literal["mvp", "business"] = "mvp"

    @model_validator(mode="after")
    def validate_judgments(self) -> "Benchmark":
        keys = {article.key for article in self.articles}
        if len(keys) != len(self.articles):
            raise ValueError("Duplicate article keys")
        pairs = {(case.company_id, case.article_key) for case in self.cases}
        if len(pairs) != len(self.cases) or any(
            case.article_key not in keys for case in self.cases
        ):
            raise ValueError("Duplicate or unknown company/article judgment")
        if len({canonical_url(article.url) for article in self.articles}) != len(self.articles):
            raise ValueError("Duplicate benchmark URLs")
        return self


def match_corpus(benchmark: Benchmark, articles: tuple[Article, ...]) -> dict[str, Article]:
    indexed = {canonical_url(article.source.url or ""): article for article in articles}
    if any(digest(article.source.text) != article.content_sha256 for article in articles):
        raise ValueError("Benchmark text does not match its content hash")
    result: dict[str, Article] = {}
    for judged in benchmark.articles:
        article = indexed.get(canonical_url(judged.url))
        if (
            article is None
            or article.content_sha256 != judged.content_sha256
            or article.source.published_at != judged.published_at
        ):
            raise ValueError("Benchmark source missing or changed: " + judged.key)
        result[judged.key] = article
    return result


async def collect_benchmark(
    collector: NewsCollector, benchmark: Benchmark, fetched_at: datetime
) -> tuple[tuple[Article, ...], tuple[str, ...]]:
    articles: list[Article] = []
    errors: list[str] = []
    for judged in benchmark.articles:
        try:
            html = (await collector.fetch(judged.url)).decode("utf-8-sig")
            article = parse_article(html, judged.url, judged.published_at, fetched_at)
            if article.content_sha256 != judged.content_sha256:
                errors.append(judged.key + ":content_changed")
                continue
            articles.append(article)
        except Exception as error:
            errors.append(judged.key + ":" + type(error).__name__)
    return tuple(articles), tuple(errors)


class ArticleExtractionScore(AgentModel):
    article_key: str
    state: str
    error_code: str | None = None
    expected: int
    matched: int
    returned: int
    unexpected: int
    unjudged: int
    candidates: int = 0
    rejected: int = 0
    rejection_codes: tuple[str, ...] = ()


class CompanyScore(AgentModel):
    company_id: str
    audience_role: AudienceRole | None
    expected_article_keys: tuple[str, ...]
    returned_article_keys: tuple[str, ...]
    missed_article_keys: tuple[str, ...]
    irrelevant_article_keys: tuple[str, ...]
    chronological_article_keys: tuple[str, ...]


class BenchmarkResult(AgentModel):
    benchmark_version: str
    model: str
    prompt_version: str
    split: str | None
    distinct_company_article_pairs: int
    positive_pairs: int
    positive_found: int
    irrelevant_returned: int
    judged_at_5: int
    relevant_at_5: int
    unjudged_at_5: int
    chronological_relevant_at_5: int
    chronological_judged_at_5: int
    extraction: tuple[ArticleExtractionScore, ...]
    companies: tuple[CompanyScore, ...]
    elapsed_ms: int
    evidence_version: str | None = None


def evaluate_benchmark(
    repository: Repository,
    benchmark: Benchmark,
    articles: tuple[Article, ...],
    model: str,
    role: AudienceRole | None = None,
    *,
    split: str | None = None,
) -> BenchmarkResult:
    started = perf_counter()
    corpus = match_corpus(benchmark, articles)
    selected = {
        article.key: article
        for article in benchmark.articles
        if split is None or article.split == split
    }
    if not selected:
        raise ValueError("Empty benchmark split")
    events: list[StoredEvent] = []
    scores: list[ArticleExtractionScore] = []
    for article_key, judged in selected.items():
        article = corpus[article_key]
        key = digest(json.dumps((article.content_sha256, model, PROMPT_VERSION)))
        record = repository.get_extraction(key)
        actual: tuple[StoredEvent, ...] = ()
        state, error = "pending", None
        codes: tuple[str, ...] = ()
        if record is not None:
            state, error = record.state, record.error_type
            codes = record.rejected_event_codes
            if record.state == "completed" and record.batch is not None:
                raw = record.raw_batch or record.batch
                batch, codes = validate_events(raw, article)
                actual = materialize(article, batch)
                events.extend(actual)
                if raw.events and not batch.events:
                    state, error = "failed", "all_events_rejected"
                elif codes:
                    state = "partial"
        unmatched = list(actual)
        matched = 0
        for expected in judged.expected_events:
            for index, event in enumerate(unmatched):
                if expected.matches(event):
                    matched += 1
                    unmatched.pop(index)
                    break
        scores.append(
            ArticleExtractionScore(
                article_key=article_key,
                state=state,
                error_code=error,
                expected=len(judged.expected_events),
                matched=matched,
                returned=len(actual),
                unexpected=len(unmatched) if judged.exhaustive_events else 0,
                unjudged=0 if judged.exhaustive_events else len(unmatched),
                candidates=len(record.raw_batch.events)
                if record and record.raw_batch
                else len(actual),
                rejected=len(codes),
                rejection_codes=codes,
            )
        )
    merged = merge_events(tuple(events))
    source_keys = {corpus[key].source.source_id: key for key in selected}
    cases = [case for case in benchmark.cases if case.article_key in selected]
    companies: list[CompanyScore] = []
    expected_total = found = wrong = judged_top = positive_top = unjudged_top = base_hits = (
        base_judged
    ) = 0
    chronological = tuple(
        article.key
        for article in sorted(
            selected.values(), key=lambda item: (-item.published_at.timestamp(), item.key)
        )
        if benchmark.as_of - timedelta(days=30) <= article.published_at <= benchmark.as_of
    )[:5]
    for company_id in sorted({case.company_id for case in cases}):
        company = repository.get_company(company_id)
        if company.ambiguous or company.source.file_sha256 != benchmark.company_snapshot:
            raise ValueError("Benchmark company snapshot missing, changed or ambiguous")
        judgments = {
            case.article_key: case.relevant for case in cases if case.company_id == company_id
        }
        ranked = rank_events(company, merged, role, as_of=benchmark.as_of, limit=100)
        indexed = {event.event_id: event for event in merged}
        returned = tuple(
            dict.fromkeys(
                source_keys[fact.source_id]
                for result in ranked
                for fact in indexed[result.event_id].context.facts
                if fact.source_id in source_keys
            )
        )
        positive = {key for key, relevant in judgments.items() if relevant}
        negative = set(judgments) - positive
        expected_total += len(positive)
        found += len(positive.intersection(returned))
        wrong += len(negative.intersection(returned))
        for key in returned[:5]:
            judged_top += key in judgments
            positive_top += key in positive
            unjudged_top += key not in judgments
        base_hits += len(positive.intersection(chronological))
        base_judged += len(set(judgments).intersection(chronological))
        companies.append(
            CompanyScore(
                company_id=company_id,
                audience_role=role,
                expected_article_keys=tuple(sorted(positive)),
                returned_article_keys=returned,
                missed_article_keys=tuple(sorted(positive - set(returned))),
                irrelevant_article_keys=tuple(sorted(negative.intersection(returned))),
                chronological_article_keys=chronological,
            )
        )
    return BenchmarkResult(
        benchmark_version=benchmark.version,
        model=model,
        prompt_version=PROMPT_VERSION,
        split=split,
        distinct_company_article_pairs=len(cases),
        positive_pairs=expected_total,
        positive_found=found,
        irrelevant_returned=wrong,
        judged_at_5=judged_top,
        relevant_at_5=positive_top,
        unjudged_at_5=unjudged_top,
        chronological_relevant_at_5=base_hits,
        chronological_judged_at_5=base_judged,
        extraction=tuple(scores),
        companies=tuple(companies),
        elapsed_ms=round((perf_counter() - started) * 1000),
        evidence_version=EVIDENCE_VERSION,
    )
