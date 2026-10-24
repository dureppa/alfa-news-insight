"""Explicit, local-only comparison on fixed labelled queries; no LLM or deployment."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from statistics import median
from time import perf_counter

from dotenv import dotenv_values
from pydantic import TypeAdapter

from agent.bank_rag import bank_database_url
from agent.bank_rag.evaluation import EvalCase
from agent.bank_rag.models import SEARCH_VERSION
from agent.bank_rag.semantic_experiment import SemanticIndex
from agent.bank_rag.storage import BankRepository
from agent.execution import FetchRequest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--encoder-dir", type=Path, required=True)
    parser.add_argument("--cases", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    values = {k: v for k, v in dotenv_values(args.env_file).items() if v is not None}
    values.update(os.environ)
    repository = BankRepository(bank_database_url(values))
    fragments = repository.corpus_fragments(args.corpus)
    suites: dict[str, tuple[EvalCase, ...]] = {
        p.name: TypeAdapter(tuple[EvalCase, ...]).validate_json(p.read_text()) for p in args.cases
    }
    known = {f.id for f in fragments}
    if any(set(c.expected_fragment_ids) - known for cases in suites.values() for c in cases):
        raise ValueError("Labels do not belong to this corpus")
    from recommendations.encoder import MODEL_ID, LocalE5Encoder

    started = perf_counter()
    encoder = LocalE5Encoder(args.encoder_dir)
    model_load_ms = (perf_counter() - started) * 1000
    started = perf_counter()
    index = SemanticIndex(fragments, encoder)
    index_ms = (perf_counter() - started) * 1000
    rows: list[dict[str, object]] = []
    summaries: list[dict[str, object]] = []
    for suite, cases in suites.items():
        for method in ("postgres-periods", "e5-top5-periods"):
            hits = negatives = positive_count = negative_count = top1 = characters = 0
            query_times: list[float] = []
            for case in cases:
                started = perf_counter()
                scores: dict[str, float] = {}
                if method == "postgres-periods":
                    found = repository.search(args.corpus, FetchRequest(query=case.query, limit=5))
                else:
                    ranked = index.search(case.query)
                    found = tuple(f for f, _ in ranked)
                    scores = {f.id: round(score, 6) for f, score in ranked}
                elapsed_ms = (perf_counter() - started) * 1000
                ranks = [i + 1 for i, f in enumerate(found) if f.id in case.expected_fragment_ids]
                top1 += case.positive and bool(ranks) and min(ranks) == 1
                characters += sum(len(f.text) for f in found)
                query_times.append(elapsed_ms)
                positive_count += case.positive
                negative_count += not case.positive
                hits += case.positive and bool(ranks)
                negatives += not case.positive and bool(found)
                rows.append(
                    dict(
                        suite=suite,
                        method=method,
                        query=case.query,
                        positive=case.positive,
                        hit_at_5=bool(ranks),
                        first_relevant_rank=min(ranks) if ranks else None,
                        elapsed_ms=round(elapsed_ms, 2),
                        characters=sum(len(f.text) for f in found),
                        results=[
                            dict(
                                fragment_id=f.id,
                                score=scores.get(f.id),
                                labelled_relevant=f.id in case.expected_fragment_ids,
                            )
                            for f in found
                        ],
                    )
                )
            summaries.append(
                dict(
                    suite=suite,
                    method=method,
                    positive_hits=hits,
                    positive_top1_hits=top1,
                    returned_characters=characters,
                    median_query_ms=round(median(query_times), 2),
                    positive_queries=positive_count,
                    false_positive_negatives=negatives,
                    negative_queries=negative_count,
                )
            )
    report = dict(
        corpus=args.corpus,
        corpus_fingerprint=repository.corpus_info(args.corpus)["fingerprint"],
        corpus_size=len(fragments),
        search_version=SEARCH_VERSION,
        encoder=MODEL_ID,
        dimension=index.dimension,
        new_llm_calls=0,
        model_load_ms=round(model_load_ms, 2),
        index_ms=round(index_ms, 2),
        cases_sha256={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in args.cases},
        input_sha256=hashlib.sha256(
            json.dumps([(f.id, f.text) for f in fragments], ensure_ascii=False).encode()
        ).hexdigest(),
        limitations=[
            "Development queries, not independent holdout.",
            "E5 top-5 has no calibrated abstention threshold; scores are not confidence.",
            "Explicit period presence is necessary but does not bind a year to a particular financial claim.",
            "Index is bounded and in memory for this experiment; not an API retrieval backend.",
        ],
        summaries=summaries,
        cases=rows,
    )
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(summaries, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
