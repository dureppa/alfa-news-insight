"""Compare retrieval and final ranking with identical frozen article judgments."""

import json
import math
from datetime import datetime, timedelta
from time import perf_counter

from agent.contracts import AgentModel, AudienceRole
from recommendations.benchmark import Benchmark, match_corpus
from recommendations.extraction import PROMPT_VERSION, materialize, validate_batch
from recommendations.models import Article, StoredEvent
from recommendations.news import digest
from recommendations.rules import RULES_VERSION
from recommendations.semantic import TEXT_VERSION, SemanticSearch
from recommendations.service import rank_events
from recommendations.storage import Repository, merge_events


class RankingMetrics(AgentModel):
    company_id: str
    method: str
    article_keys: tuple[str, ...]
    relevant: int
    irrelevant: int
    unjudged: int
    positives: int
    precision_at_k: float
    recall_at_k: float | None
    ndcg_at_k: float | None


class MethodMetrics(AgentModel):
    method: str
    relevant: int
    irrelevant: int
    unjudged: int
    precision_at_k: float
    recall_at_k: float | None
    mean_ndcg_at_k: float | None


class SemanticEvaluation(AgentModel):
    benchmark_version: str
    annotation_note: str
    embedding_model: str
    extraction_model: str
    extraction_prompt_version: str
    extractions_missing: int
    extractions_failed: int
    text_version: str
    rules_version: str
    company_snapshot: str
    event_snapshot_sha256: str
    as_of: datetime
    audience_role: AudienceRole | None
    k: int
    companies: int
    corpus_articles: int
    methods: tuple[MethodMetrics, ...]
    rankings: tuple[RankingMetrics, ...]
    elapsed_ms: int


def score_ranking(
    company_id: str, method: str, returned: tuple[str, ...], labels: dict[str, bool], k: int
) -> RankingMetrics:
    if not 1 <= k <= 100:
        raise ValueError("k must be 1..100")
    if len(set(returned)) != len(returned):
        raise ValueError("Ranking must contain distinct documents")
    top = returned[:k]
    positives = sum(labels.values())
    hits = sum(labels.get(key) is True for key in top)
    unknown = sum(key not in labels for key in top)
    dcg = sum(1 / math.log2(rank + 2) for rank, key in enumerate(top) if labels.get(key) is True)
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(k, positives)))
    return RankingMetrics(
        company_id=company_id,
        method=method,
        article_keys=top,
        relevant=hits,
        irrelevant=len(top) - hits - unknown,
        unjudged=unknown,
        positives=positives,
        precision_at_k=hits / k,
        recall_at_k=hits / positives if positives else None,
        # Unjudged is reported separately; incomplete labels cannot establish final quality.
        ndcg_at_k=dcg / ideal if ideal else None,
    )


def evaluate_semantic(
    repository: Repository,
    search: SemanticSearch,
    benchmark: Benchmark,
    articles: tuple[Article, ...],
    role: AudienceRole | None,
    *,
    extraction_model: str,
    k: int = 5,
) -> SemanticEvaluation:
    started = perf_counter()
    if not 1 <= k <= 100:
        raise ValueError("k must be 1..100")
    corpus = match_corpus(benchmark, articles)
    since = benchmark.as_of - timedelta(days=30)
    corpus = {
        key: article
        for key, article in corpus.items()
        if article.source.published_at and since <= article.source.published_at <= benchmark.as_of
    }
    source_keys = {article.source.source_id: key for key, article in corpus.items()}
    judgments = [case for case in benchmark.cases if case.article_key in corpus]
    if not judgments:
        raise ValueError("Empty benchmark judgments in selected window")
    materialized: list[StoredEvent] = []
    missing = failed = 0
    for article in corpus.values():
        key = digest(json.dumps((article.content_sha256, extraction_model, PROMPT_VERSION)))
        record = repository.get_extraction(key)
        if record is None:
            missing += 1
        elif record.state != "completed" or record.batch is None:
            failed += 1
        else:
            materialized.extend(materialize(article, validate_batch(record.batch, article)))
    # Reconstruct only the pinned articles, never enrich the benchmark with other live sources.
    events = merge_events(tuple(materialized))
    dates = {article.key: article.published_at for article in benchmark.articles}
    chronology = tuple(sorted(corpus, key=lambda key: (-dates[key].timestamp(), key)))
    rows: list[RankingMetrics] = []
    for company_id in sorted({case.company_id for case in judgments}):
        company = repository.get_company(company_id)
        if company.ambiguous or company.source.file_sha256 != benchmark.company_snapshot:
            raise ValueError("Benchmark company snapshot missing, changed or ambiguous")
        labels = {
            case.article_key: case.relevant for case in judgments if case.company_id == company_id
        }
        candidates = search.search_articles(company, role, tuple(corpus.values()))
        rows.append(
            score_ranking(
                company_id,
                "semantic_candidates",
                tuple(source_keys[hit.document_id] for hit in candidates),
                labels,
                k,
            )
        )
        rows.append(score_ranking(company_id, "chronological", chronology, labels, k))
        rules = rank_events(company, events, role, as_of=benchmark.as_of, limit=100)
        eligible = {item.event_id for item in rules}
        similarities = search.score_events(
            company, role, tuple(event for event in events if event.event_id in eligible)
        )
        hybrid = rank_events(
            company, events, role, as_of=benchmark.as_of, limit=100, semantic_scores=similarities
        )
        indexed = {event.event_id: event for event in events}
        for method, ranked in (("rules", rules), ("hybrid", hybrid)):
            keys = tuple(
                dict.fromkeys(
                    source_keys[fact.source_id]
                    for item in ranked
                    for fact in indexed[item.event_id].context.facts
                    if fact.source_id in source_keys
                )
            )
            rows.append(score_ranking(company_id, method, keys, labels, k))
    methods: list[MethodMetrics] = []
    for method in ("semantic_candidates", "chronological", "rules", "hybrid"):
        selected = [row for row in rows if row.method == method]
        positives = sum(row.positives for row in selected)
        ndcg = [row.ndcg_at_k for row in selected if row.ndcg_at_k is not None]
        hits = sum(row.relevant for row in selected)
        methods.append(
            MethodMetrics(
                method=method,
                relevant=hits,
                irrelevant=sum(row.irrelevant for row in selected),
                unjudged=sum(row.unjudged for row in selected),
                precision_at_k=hits / (k * len(selected)) if selected else 0,
                recall_at_k=hits / positives if positives else None,
                mean_ndcg_at_k=sum(ndcg) / len(ndcg) if ndcg else None,
            )
        )
    return SemanticEvaluation(
        benchmark_version=benchmark.version,
        annotation_note=benchmark.annotation_note,
        embedding_model=search.encoder.model_id,
        extraction_model=extraction_model,
        extraction_prompt_version=PROMPT_VERSION,
        extractions_missing=missing,
        extractions_failed=failed,
        text_version=TEXT_VERSION,
        rules_version=RULES_VERSION,
        company_snapshot=benchmark.company_snapshot,
        event_snapshot_sha256=digest(
            "\n".join(
                event.model_dump_json() for event in sorted(events, key=lambda item: item.event_id)
            )
        ),
        as_of=benchmark.as_of,
        audience_role=role,
        k=k,
        companies=len({case.company_id for case in judgments}),
        corpus_articles=len(corpus),
        methods=tuple(methods),
        rankings=tuple(rows),
        elapsed_ms=round((perf_counter() - started) * 1000),
    )
