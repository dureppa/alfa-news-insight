"""VPS-only CPU benchmark on frozen real inputs; never connects to a database/API."""

import argparse
import json
import resource
from pathlib import Path
from time import perf_counter

from recommendations.encoder import LocalE5Encoder
from recommendations.hybrid import hybrid_candidates
from recommendations.quality_suite import FrozenCorpus
from recommendations.reranker import LocalCrossEncoder, rerank_candidates
from recommendations.reranker_models import MemoryPairScores
from recommendations.semantic import SemanticSearch, VectorRecord


class Vectors:
    def __init__(self, path: Path) -> None:
        self.records = {
            r.key: r
            for line in path.read_text().splitlines()
            if (r := VectorRecord.model_validate_json(line))
        }
        self.created = 0

    def get_vectors(self, keys: tuple[str, ...]) -> tuple[VectorRecord, ...]:
        return tuple(self.records[k] for k in keys if k in self.records)

    def save_vectors(self, records: tuple[VectorRecord, ...]) -> None:
        self.created += len(records)
        self.records.update((r.key, r) for r in records)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--vectors", type=Path, required=True)
    parser.add_argument("--encoder-dir", type=Path, required=True)
    parser.add_argument("--reranker-dir", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    corpus = FrozenCorpus.model_validate_json(args.inputs.read_bytes())
    started = perf_counter()
    cache = Vectors(args.vectors)
    search = SemanticSearch(LocalE5Encoder(args.encoder_dir, threads=1), cache)
    cross = LocalCrossEncoder(args.reranker_dir)
    startup_ms = (perf_counter() - started) * 1000
    pairs = MemoryPairScores()
    runs = []
    # One first-use neutral/company pass and one audience pass, then score-cache reuse.
    for company in corpus.companies[:3]:
        started = perf_counter()
        candidates = hybrid_candidates(company, corpus.cards, search, corpus.as_of, 30)
        retrieval_ms = (perf_counter() - started) * 1000
        for repeat in range(2):
            started = perf_counter()
            result = rerank_candidates(
                company,
                "finance",
                candidates,
                corpus.cards,
                cross,
                pairs,
                min_company_score=-100,
            )
            runs.append(
                {
                    "company_id": company.company_id,
                    "warm": bool(repeat),
                    "candidates": len(candidates),
                    "retrieval_ms": retrieval_ms,
                    "rerank_ms": (perf_counter() - started) * 1000,
                    "scored_pairs": result.scored_pairs,
                    "cache_hits": result.cache_hits,
                    "neutral_scores": sorted(
                        r.score
                        for r in pairs.scores.values()
                        if r.company_id == company.company_id and r.role is None
                    ),
                }
            )
    report = {
        "encoder": search.encoder.model_id,
        "reranker": cross.model_id,
        "threads": 1,
        "batch_pairs": 4,
        "max_tokens": 512,
        "llm_calls": 0,
        "articles": len(corpus.cards),
        "startup_ms": startup_ms,
        "new_embedding_vectors": cache.created,
        "max_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        "runs": runs,
        "limitation": "Single VPS run, cold pair cache then warm; not HTTP latency or judged full-corpus relevance. cutoff=-100 only for worst-case all-pair timing.",
    }
    with args.out.open("x") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
