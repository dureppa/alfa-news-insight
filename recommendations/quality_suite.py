"""Offline, exhaustive company/article evaluation. No database or model API access."""

import argparse
import csv
import json
import math
from datetime import datetime
from pathlib import Path
from time import perf_counter
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from agent.contracts import AgentModel, AudienceRole, NonBlank
from recommendations.article_models import PreparedArticle
from recommendations.benchmark import AudienceGrades
from recommendations.models import CompanyRecord
from recommendations.news import digest

ImpactKind = Literal["risk", "opportunity", "watch"]


class SuiteArticle(AgentModel):
    source_id: NonBlank
    content_sha256: NonBlank
    title: NonBlank
    url: NonBlank
    event_group: NonBlank
    split: Literal["development", "holdout"]


class SuiteJudgment(AgentModel):
    company_id: NonBlank
    source_id: NonBlank
    applicability: int = Field(ge=0, le=2, strict=True)
    utility: AudienceGrades
    impact_kind: ImpactKind
    reason: NonBlank
    conditions: tuple[NonBlank, ...] = ()

    @model_validator(mode="after")
    def check_applicability(self) -> "SuiteJudgment":
        if self.applicability == 0 and any(self.utility.for_role(r) for r in ROLES):
            raise ValueError("An unrelated article cannot gain utility from a role")
        if self.impact_kind != "watch" and self.applicability == 0:
            raise ValueError("An unrelated article cannot establish personal impact")
        return self


ROLES: tuple[AudienceRole, ...] = ("management", "finance", "risk")


class QualitySuite(AgentModel):
    version: NonBlank
    inputs_sha256: NonBlank
    as_of: AwareDatetime
    reviewer: Literal["author", "human"]
    annotation_note: NonBlank
    profile_versions: dict[str, str]
    articles: tuple[SuiteArticle, ...]
    judgments: tuple[SuiteJudgment, ...]

    @model_validator(mode="after")
    def check_matrix(self) -> "QualitySuite":
        ids = {a.source_id for a in self.articles}
        pairs = {(j.company_id, j.source_id) for j in self.judgments}
        expected = {(c, s) for c in self.profile_versions for s in ids}
        if not ids or not self.profile_versions or len(ids) != len(self.articles):
            raise ValueError("Empty or duplicate suite articles/profiles")
        if pairs != expected or len(pairs) != len(self.judgments):
            raise ValueError("Suite requires exactly one judgment per company/article pair")
        splits: dict[str, str] = {}
        for article in self.articles:
            if splits.setdefault(article.event_group, article.split) != article.split:
                raise ValueError("Versions of an event must stay in the same split")
        return self


class FrozenCorpus(AgentModel):
    as_of: AwareDatetime
    companies: tuple[CompanyRecord, ...]
    cards: tuple[PreparedArticle, ...]


class RankingSample(AgentModel):
    company_id: NonBlank
    role: AudienceRole
    source_ids: tuple[NonBlank, ...]
    impact_kinds: dict[str, ImpactKind] = Field(default_factory=dict)
    topics: dict[str, str] = Field(default_factory=dict)
    elapsed_ms: float = Field(default=0, ge=0, allow_inf_nan=False)


def score_sample(
    suite: QualitySuite, sample: RankingSample, *, split: str | None = None
) -> dict[str, float | int | None]:
    """Fixed five slots; unjudged results fail rather than silently become negatives."""
    allowed = {a.source_id for a in suite.articles if split is None or a.split == split}
    if not allowed or sample.company_id not in suite.profile_versions:
        raise ValueError("Unknown profile or empty evaluation split")
    if len(set(sample.source_ids)) != len(sample.source_ids):
        raise ValueError("Duplicate ranked source")
    if not set(sample.source_ids) <= allowed:
        raise ValueError("Unjudged article or article outside selected split")
    labels = {
        j.source_id: j
        for j in suite.judgments
        if j.company_id == sample.company_id and j.source_id in allowed
    }
    grades = [labels[s].utility.for_role(sample.role) for s in sample.source_ids[:5]]
    ideal = sorted((j.utility.for_role(sample.role) for j in labels.values()), reverse=True)[:5]

    def dcg(values: list[int]) -> float:
        return sum((math.pow(2, g) - 1) / math.log2(i + 2) for i, g in enumerate(values))

    positives = {s for s, j in labels.items() if j.utility.for_role(sample.role) >= 2}
    typed = [(labels[s].impact_kind, k) for s, k in sample.impact_kinds.items() if s in labels]
    if set(sample.impact_kinds) - set(sample.source_ids):
        raise ValueError("Impact predictions must describe returned sources")
    return {
        "p1": int(bool(grades and grades[0] >= 2)),
        "p5": sum(g >= 2 for g in grades) / 5,
        "ndcg5": dcg(grades) / dcg(ideal) if dcg(ideal) else None,
        "recall": len(positives.intersection(sample.source_ids)) / len(positives)
        if positives
        else None,
        "returned": len(sample.source_ids),
        "empty_feed": int(not sample.source_ids),
        "five_returned": int(len(sample.source_ids) >= 5),
        "five_useful": int(sum(g >= 2 for g in grades) >= 5),
        "unique_known_topics_top5": len(
            {
                sample.topics[s]
                for s in sample.source_ids[:5]
                if sample.topics.get(s) not in {None, "unknown"}
            }
        ),
        "unknown_topic_positions": sum(
            sample.topics.get(s, "unknown") == "unknown" for s in sample.source_ids[:5]
        ),
        "missing_top5": max(0, 5 - len(grades)),
        "impact_judged": len(typed),
        "impact_correct": sum(expected == actual for expected, actual in typed),
        "unsupported_direction": sum(
            actual != "watch" and expected != actual for expected, actual in typed
        ),
    }


def validate_corpus(suite: QualitySuite, corpus: FrozenCorpus) -> None:
    companies = {c.company_id: c for c in corpus.companies}
    cards = {c.article.source.source_id: c for c in corpus.cards}
    if corpus.as_of != suite.as_of:
        raise ValueError("Calculation date differs from frozen suite")
    for company_id, version in suite.profile_versions.items():
        company = companies.get(company_id)
        if company is None or company.ambiguous or company.source.source_id != version:
            raise ValueError("Company snapshot missing, changed or ambiguous")
    for article in suite.articles:
        card = cards.get(article.source_id)
        if (
            card is None
            or card.article.content_sha256 != article.content_sha256
            or digest(card.article.source.text) != article.content_sha256
            or card.article.source.title != article.title
            or card.article.source.url != article.url
        ):
            raise ValueError("Frozen article missing or changed")


def run_baseline(
    suite: QualitySuite,
    corpus: FrozenCorpus,
    encoder_dir: Path,
    split: str,
    *,
    include_hybrid: bool = False,
    reranker_dir: Path | None = None,
    company_cutoff: float = 0.0,
) -> dict[str, object]:
    from recommendations.article_recommendations import (
        ARTICLE_RANKING_VERSION,
        DEFAULT_MIN_SCORE,
        ArticleRecommendationService,
        current_articles,
    )
    from recommendations.encoder import LocalE5Encoder
    from recommendations.hybrid import HybridArticleService, hybrid_candidates
    from recommendations.impact import assess_company_article, extract_features
    from recommendations.refresh_settings import RefreshSettings
    from recommendations.reranker import LocalCrossEncoder, rerank_candidates
    from recommendations.reranker_models import MemoryPairScores
    from recommendations.semantic import SemanticSearch, VectorRecord

    validate_corpus(suite, corpus)
    ids = {a.source_id for a in suite.articles if a.split == split}
    if not ids:
        raise ValueError("Empty evaluation split")
    cards = tuple(c for c in corpus.cards if c.article.source.source_id in ids)

    class Cache:
        def __init__(self) -> None:
            self.vectors: dict[str, VectorRecord] = {}

        def get_vectors(self, keys: tuple[str, ...]) -> tuple[VectorRecord, ...]:
            return tuple(self.vectors[k] for k in keys if k in self.vectors)

        def save_vectors(self, records: tuple[VectorRecord, ...]) -> None:
            self.vectors.update((r.key, r) for r in records)

        def get_company(self, company_id: str) -> CompanyRecord:
            return next(c for c in corpus.companies if c.company_id == company_id)

        def list_cards(self) -> tuple[PreparedArticle, ...]:
            return cards

        def get_card(self, source_id: str) -> PreparedArticle:
            return next(c for c in cards if c.article.source.source_id == source_id)

        def save_page_snapshot(self, key: str, expires_at: datetime, payload: str) -> None:
            raise RuntimeError("Evaluation never paginates")

        def get_page_snapshot(self, key: str, now: datetime) -> str | None:
            raise RuntimeError("Evaluation never paginates")

    cache = Cache()
    encoder = LocalE5Encoder(encoder_dir)
    service = ArticleRecommendationService(cache, SemanticSearch(encoder, cache))
    hybrid = HybridArticleService(cache, service.semantic)
    cross = LocalCrossEncoder(reranker_dir) if reranker_dir is not None else None
    pair_cache = MemoryPairScores()
    cross_version = RefreshSettings(
        engine="cross_encoder", min_company_score=company_cutoff
    ).version(encoder.model_id)
    eligible = current_articles(cards, suite.as_of, 30, encoder.model_id)
    chronological = tuple(
        c.article.source.source_id
        for c in sorted(
            eligible,
            key=lambda c: (
                -(c.article.source.published_at or suite.as_of).timestamp(),
                c.article.source.source_id,
            ),
        )
    )
    runs: dict[str, list[dict[str, object]]] = {"chronological": [], ARTICLE_RANKING_VERSION: []}
    if include_hybrid:
        runs[hybrid.ranking_version] = []
    if cross is not None:
        runs[cross_version] = []
    for company in corpus.companies:
        if company.company_id not in suite.profile_versions:
            continue
        types = {
            c.article.source.source_id: assess_company_article(
                company.profile, c.article.source
            ).kind
            for c in cards
        }
        topics = {
            c.article.source.source_id: "+".join(
                sorted({signal.topic for signal in extract_features(c.article.source).signals})
            )
            or "unknown"
            for c in cards
        }
        for role in ROLES:
            started = perf_counter()
            ranked = service._rank(company, role, cards, suite.as_of, 30, DEFAULT_MIN_SCORE)
            elapsed = (perf_counter() - started) * 1000
            for method, sources in (
                ("chronological", chronological),
                (ARTICLE_RANKING_VERSION, tuple(r.source_id for r in ranked)),
            ):
                sample = RankingSample(
                    company_id=company.company_id,
                    role=role,
                    source_ids=sources,
                    impact_kinds={s: types[s] for s in sources},
                    topics={s: topics[s] for s in sources},
                    elapsed_ms=elapsed if method != "chronological" else 0,
                )
                runs[method].append(
                    {
                        "sample": sample.model_dump(mode="json"),
                        "metrics": score_sample(suite, sample, split=split),
                    }
                )
            if include_hybrid:
                started = perf_counter()
                found = hybrid._rank(company, role, cards, suite.as_of, 30, -1.0)
                sample = RankingSample(
                    company_id=company.company_id,
                    role=role,
                    source_ids=tuple(r.source_id for r in found),
                    impact_kinds={r.source_id: types[r.source_id] for r in found},
                    topics={r.source_id: topics[r.source_id] for r in found},
                    elapsed_ms=(perf_counter() - started) * 1000,
                )
                runs[hybrid.ranking_version].append(
                    {
                        "sample": sample.model_dump(mode="json"),
                        "metrics": score_sample(suite, sample, split=split),
                    }
                )
            if cross is not None:
                started = perf_counter()
                candidates = hybrid_candidates(company, cards, service.semantic, suite.as_of, 30)
                reranked = rerank_candidates(
                    company,
                    role,
                    candidates,
                    cards,
                    cross,
                    pair_cache,
                    min_company_score=company_cutoff,
                )
                sample = RankingSample(
                    company_id=company.company_id,
                    role=role,
                    source_ids=tuple(r.source_id for r in reranked.articles),
                    impact_kinds={r.source_id: types[r.source_id] for r in reranked.articles},
                    topics={r.source_id: topics[r.source_id] for r in reranked.articles},
                    elapsed_ms=(perf_counter() - started) * 1000,
                )
                runs[cross_version].append(
                    {
                        "sample": sample.model_dump(mode="json"),
                        "metrics": score_sample(suite, sample, split=split),
                        "scored_pairs": reranked.scored_pairs,
                        "pair_cache_hits": reranked.cache_hits,
                    }
                )
    return {
        "suite_version": suite.version,
        "suite_sha256": digest(suite.model_dump_json()),
        "as_of": suite.as_of.isoformat(),
        "split": split,
        "reviewer": suite.reviewer,
        "encoder": encoder.model_id,
        "reranker_model": cross.model_id if cross else None,
        "company_cutoff": company_cutoff if cross else None,
        "llm_calls": 0,
        "runs": runs,
        "limitation": "Small author-labelled exhaustive mini-corpus; not independent user validation or full-corpus recall.",
    }


def export_blind(suite: QualitySuite, corpus: FrozenCorpus, output: Path) -> None:
    validate_corpus(suite, corpus)
    # Round robin covers every profile; within each, hash order hides method/labels.
    holdout = {a.source_id for a in suite.articles if a.split == "holdout"}
    groups = [
        sorted(
            (j for j in suite.judgments if j.company_id == company_id and j.source_id in holdout),
            key=lambda j: digest(j.company_id + j.source_id),
        )
        for company_id in sorted(suite.profile_versions)
    ]
    cases = [
        row[index] for index in range(max(map(len, groups))) for row in groups if index < len(row)
    ][:20]
    cards = {c.article.source.source_id: c for c in corpus.cards}
    companies = {c.company_id: c for c in corpus.companies}
    with output.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            (
                "pair_id",
                "company_id",
                "known_facts",
                "title",
                "url",
                "excerpt",
                "applicability_0_1_2",
                "management_0_1_2_3",
                "finance_0_1_2_3",
                "risk_0_1_2_3",
                "impact_kind",
                "reason",
            )
        )
        for case in cases:
            article = cards[case.source_id].article.source
            writer.writerow(
                (
                    digest(case.company_id + case.source_id)[:16],
                    case.company_id,
                    " | ".join(f.text for f in companies[case.company_id].profile.facts),
                    article.title,
                    article.url,
                    article.text[:1200],
                    "",
                    "",
                    "",
                    "",
                    "",
                    "",
                )
            )


def review_impacts(suite: QualitySuite, corpus: FrozenCorpus) -> dict[str, object]:
    from recommendations.impact import FEATURE_VERSION, IMPACT_VERSION, assess_company_article

    validate_corpus(suite, corpus)
    companies = {c.company_id: c for c in corpus.companies}
    sources = {c.article.source.source_id: c.article.source for c in corpus.cards}
    matrix = {
        expected: {actual: 0 for actual in ("risk", "opportunity", "watch")}
        for expected in ("risk", "opportunity", "watch")
    }
    mismatches: list[dict[str, str]] = []
    for label in suite.judgments:
        result = assess_company_article(
            companies[label.company_id].profile, sources[label.source_id]
        )
        matrix[label.impact_kind][result.kind] += 1
        if label.impact_kind != result.kind:
            mismatches.append(
                {
                    "company_id": label.company_id,
                    "source_id": label.source_id,
                    "expected": label.impact_kind,
                    "actual": result.kind,
                    "reason": result.reason,
                }
            )
    return {
        "suite_version": suite.version,
        "suite_sha256": digest(suite.model_dump_json()),
        "impact_version": IMPACT_VERSION,
        "feature_version": FEATURE_VERSION,
        "reviewer": suite.reviewer,
        "pairs": len(suite.judgments),
        "confusion_matrix_expected_actual": matrix,
        "mismatches": mismatches,
        "llm_calls": 0,
        "limitation": "Author-labelled diagnostic set, not independent validation. Rules abstain on unsupported topics.",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("baseline", "compare", "blind", "impacts"))
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--encoder-dir", type=Path)
    parser.add_argument("--reranker-dir", type=Path)
    parser.add_argument("--company-cutoff", type=float, default=0.0)
    parser.add_argument("--split", choices=("development", "holdout"), default="holdout")
    args = parser.parse_args()
    suite = QualitySuite.model_validate_json(args.suite.read_text())
    raw_inputs = args.inputs.read_text()
    if digest(raw_inputs) != suite.inputs_sha256:
        parser.error("Frozen input file checksum differs from suite")
    corpus = FrozenCorpus.model_validate_json(raw_inputs)
    if args.command == "blind":
        export_blind(suite, corpus, args.out)
    else:
        if args.command in {"baseline", "compare"} and args.encoder_dir is None:
            parser.error("baseline requires --encoder-dir")
        result = (
            review_impacts(suite, corpus)
            if args.command == "impacts"
            else run_baseline(
                suite,
                corpus,
                args.encoder_dir,
                args.split,
                include_hybrid=args.command == "compare",
                reranker_dir=args.reranker_dir,
                company_cutoff=args.company_cutoff,
            )
        )
        with args.out.open("x", encoding="utf-8") as stream:
            stream.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
