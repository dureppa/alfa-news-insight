"""Pinned CPU-only cross-encoder and company-first relevance, with no model API."""

import argparse
import json
import math
from pathlib import Path
from typing import cast

import httpx2
import numpy as np
import numpy.typing as npt
from tokenizers import Tokenizer

from agent.contracts import AgentModel, AudienceRole
from recommendations.article_filters import activity_text
from recommendations.article_models import PreparedArticle, RankedArticle
from recommendations.article_ordering import order_articles
from recommendations.encoder import Asset, _download_asset, verified
from recommendations.hybrid import HybridCandidate, audience_priority
from recommendations.models import CompanyRecord
from recommendations.news import digest
from recommendations.reranker_models import PairReranker, PairScore, PairScoreStore

REPOSITORY = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
REVISION = "1427fd652930e4ba29e8149678df786c240d8825"
MODEL_ID = f"{REPOSITORY}@{REVISION}:quint8-avx2:512:v1"
QUERY_VERSION = "company-role-pair-v1"
DEFAULT_RERANKER_DIR = Path("/var/lib/alfa-news/models/reranker")
ASSETS = (
    Asset(
        remote="onnx/model_quint8_avx2.onnx",
        local="cross-model.onnx",
        size=118620016,
        sha256="6c2513767fb63d008a4377bef7a7a3555433d9436342bb53e35a3a72ffc52d4b",
    ),
    Asset(
        remote="tokenizer.json",
        local="cross-tokenizer.json",
        size=17082660,
        sha256="62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
    ),
)
ROLE_INTERESTS: dict[AudienceRole, str] = {
    "finance": "Финансовая аудитория: затраты, ликвидность, стоимость финансирования, платежи и финансовые обязательства.",
    "management": "Руководство: спрос, инвестиции, развитие, отраслевые изменения и существенные ограничения бизнеса.",
    "risk": "Управление рисками: регуляторные ограничения, внешняя торговля, неопределённость и нарушения операций.",
}
PRODUCT_NAMES = {
    "CL_PRODUCT_LOA_MARK": "кредит",
    "CL_PRODUCT_LEA_MARK": "лизинг",
    "CL_PRODUCT_DEP_MARK": "депозит",
    "CL_PRODUCT_ZPP_MARK": "зарплатный продукт",
    "CL_PRODUCT_RKO_MARK": "расчётное обслуживание",
    "CL_PRODUCT_GAR_MARK": "банковская гарантия",
    "FACTORING_MARK": "факторинг",
}


def download_reranker(directory: Path, client: httpx2.Client) -> int:
    directory.mkdir(parents=True, exist_ok=True)
    count = 0
    for asset in ASSETS:
        target = directory / asset.local
        if verified(target, asset):
            continue
        temporary = target.with_suffix(".part")
        with temporary.open("xb") as output:
            try:
                _download_asset(asset, output, client, repository=REPOSITORY, revision=REVISION)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        if not verified(temporary, asset):
            temporary.unlink(missing_ok=True)
            raise ValueError("Cross-encoder checksum mismatch")
        temporary.replace(target)
        count += 1
    return count


class LocalCrossEncoder:
    model_id = MODEL_ID

    def __init__(self, directory: Path = DEFAULT_RERANKER_DIR) -> None:
        if any(not verified(directory / asset.local, asset) for asset in ASSETS):
            raise ValueError("Missing or corrupt cross-encoder; download explicitly on VPS")
        import onnxruntime as ort  # type: ignore[import-untyped]

        ort.disable_telemetry_events()
        self.tokenizer = Tokenizer.from_file(str(directory / "cross-tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512, strategy="only_second")
        pad_id = self.tokenizer.token_to_id("<pad>")
        if pad_id is None:
            raise ValueError("Cross-encoder tokenizer lacks pad token")
        self.tokenizer.enable_padding(pad_id=pad_id, pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(directory / "cross-model.onnx"),
            sess_options=options,
            providers=["CPUExecutionProvider"],
        )
        self.input_names = {i.name for i in self.session.get_inputs()}

    def score(self, pairs: tuple[tuple[str, str], ...]) -> tuple[float, ...]:
        scores: list[float] = []
        for start in range(0, len(pairs), 4):
            batch = pairs[start : start + 4]
            tokens = self.tokenizer.encode_batch(list(batch))
            inputs = {
                "input_ids": np.asarray([t.ids for t in tokens], dtype=np.int64),
                "attention_mask": np.asarray([t.attention_mask for t in tokens], dtype=np.int64),
                "token_type_ids": np.asarray([t.type_ids for t in tokens], dtype=np.int64),
            }
            logits = cast(
                npt.NDArray[np.float32],
                self.session.run(None, {k: v for k, v in inputs.items() if k in self.input_names})[
                    0
                ],
            )
            values = logits.reshape(-1)
            if len(values) != len(batch) or not np.isfinite(values).all():
                raise ValueError("Invalid cross-encoder scores")
            scores.extend(float(v) for v in values)
        return tuple(scores)


def company_query(company: CompanyRecord, role: AudienceRole | None = None) -> str:
    products = ", ".join(
        name for key, name in PRODUCT_NAMES.items() if company.flags.get(key) is True
    )
    text = f"Какие новости затрагивают спрос, издержки, регулирование и развитие деятельности: {activity_text(company)[:350]} (ОКВЭД {company.okved or 'неизвестен'})?"
    if products:
        text += " В банковском наборе отмечены: " + products + "."
    if company.flags.get("FTS_FLAG") is True and company.countries:
        text += (
            " Есть сведения ФТС: "
            + ", ".join(company.countries[:5])
            + "; направление торговли неизвестно."
        )
    if role is not None:
        text += " " + ROLE_INTERESTS[role]
    return text


def document_text(item: PreparedArticle, matched: str) -> str:
    source = item.article.source
    if matched not in source.text:
        raise ValueError("Reranker evidence is absent from source")
    lead = source.text.removeprefix(source.title).strip()[:450]
    return source.title[:250] + "\n" + lead + ("\n" + matched[:700] if matched not in lead else "")


class RerankResult(AgentModel):
    articles: tuple[RankedArticle, ...]
    candidates: int
    scored_pairs: int
    cache_hits: int


def rerank_candidates(
    company: CompanyRecord,
    role: AudienceRole | None,
    candidates: tuple[HybridCandidate, ...],
    items: tuple[PreparedArticle, ...],
    model: PairReranker,
    cache: PairScoreStore,
    *,
    min_company_score: float = 0.0,
) -> RerankResult:
    if not math.isfinite(min_company_score):
        raise ValueError("Invalid company relevance cutoff")
    by_id = {i.article.source.source_id: i for i in items}
    profile_hash = digest(company.profile.model_dump_json())
    calls = hits = 0

    def evaluate(
        selected: tuple[HybridCandidate, ...], audience: AudienceRole | None
    ) -> dict[str, float]:
        nonlocal calls, hits
        query = company_query(company, audience)
        documents = {
            c.ranked.source_id: document_text(
                by_id[c.ranked.source_id], c.ranked.semantic.matched_text
            )
            for c in selected
        }
        expected = {
            source_id: PairScore(
                key=digest(
                    json.dumps(
                        (
                            company.company_id,
                            profile_hash,
                            source_id,
                            audience,
                            model.model_id,
                            QUERY_VERSION,
                            digest(query),
                            digest(doc),
                        )
                    )
                ),
                model_id=model.model_id,
                company_id=company.company_id,
                profile_sha256=profile_hash,
                source_id=source_id,
                role=audience,
                query_sha256=digest(query),
                document_sha256=digest(doc),
                score=0,
            )
            for source_id, doc in documents.items()
        }
        saved = {r.key: r for r in cache.get_pair_scores(tuple(r.key for r in expected.values()))}
        fresh = tuple(r for r in expected.values() if r.key not in saved)
        if fresh:
            values = model.score(tuple((query, documents[r.source_id]) for r in fresh))
            if len(values) != len(fresh) or not all(math.isfinite(v) for v in values):
                raise ValueError("Reranker returned invalid output")
            records = tuple(
                r.model_copy(update={"score": value})
                for r, value in zip(fresh, values, strict=True)
            )
            cache.save_pair_scores(records)
            saved.update((r.key, r) for r in records)
        calls += len(fresh)
        hits += len(expected) - len(fresh)
        for record in expected.values():
            if saved[record.key].model_copy(update={"score": 0}) != record:
                raise ValueError("Pair score cache provenance mismatch")
        return {source_id: saved[r.key].score for source_id, r in expected.items()}

    neutral = evaluate(candidates, None)
    eligible = tuple(c for c in candidates if neutral[c.ranked.source_id] >= min_company_score)
    audience = evaluate(eligible, role) if role is not None else neutral
    dates = {
        key: (when.timestamp() if (when := item.article.source.published_at) is not None else 0)
        for key, item in by_id.items()
    }
    selected = sorted(
        eligible,
        key=lambda c: (
            -audience[c.ranked.source_id],
            -audience_priority(by_id[c.ranked.source_id], role),
            -dates[c.ranked.source_id],
            c.ranked.source_id,
        ),
    )
    ranked = tuple(
        c.ranked.model_copy(
            update={
                "reranker_score": audience[c.ranked.source_id],
                "role_priority": audience_priority(by_id[c.ranked.source_id], role),
                "role_reason": ROLE_INTERESTS[role] if role else None,
            }
        )
        for c in selected
    )
    result = tuple(
        r.model_copy(update={"rank": index})
        for index, r in enumerate(order_articles(ranked, by_id, macro_limit=1), 1)
    )
    return RerankResult(
        articles=result, candidates=len(candidates), scored_pairs=calls, cache_hits=hits
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("download",))
    parser.add_argument("--directory", type=Path, default=DEFAULT_RERANKER_DIR)
    args = parser.parse_args()
    with httpx2.Client(timeout=60, follow_redirects=True, trust_env=False) as client:
        count = download_reranker(args.directory, client)
    print(json.dumps({"downloaded_assets": count, "model_id": MODEL_ID}))


if __name__ == "__main__":
    main()
