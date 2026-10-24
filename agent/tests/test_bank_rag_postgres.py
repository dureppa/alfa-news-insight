"""Integration only against an explicit dedicated *_test database."""

import os
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
from pydantic import SecretStr

from agent.bank_rag.models import (
    BankDocument,
    ChunkSettings,
    CorpusManifest,
    SearchUnavailableError,
    Selection,
    TextRegion,
)
from agent.bank_rag.storage import BankRepository
from agent.contracts import AgentContext, AnalysisDraft
from agent.execution import FetchRequest
from agent.run_records import RunSnapshot


@pytest.fixture
def bank_repository() -> tuple[BankRepository, CorpusManifest]:
    dsn = os.environ.get("BANK_RAG_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set BANK_RAG_TEST_DATABASE_URL to a dedicated *_test database")
    if not str(conninfo_to_dict(dsn).get("dbname", "")).endswith("_test"):
        raise ValueError("Bank retrieval tests require a database ending in _test")
    repository = BankRepository(SecretStr(dsn))
    with repository.connect() as connection:
        connection.execute(
            Path("pdf_ingestion/src/alfa_pdf_ingestion/sql/001_initial.sql").read_text()
        )
        digest = uuid4().hex * 2
        doc_row = connection.execute(
            "INSERT INTO pdf_ingestion.documents(source_sha256) VALUES (%s) RETURNING id", (digest,)
        ).fetchone()
        assert doc_row is not None
        doc = doc_row[0]
        pub_row = connection.execute(
            "INSERT INTO pdf_ingestion.publications(document_id,metadata_sha256,source_metadata) VALUES (%s,%s,%s) RETURNING id",
            (
                doc,
                digest,
                Jsonb({"title": "Синтетическая аналитика", "original_filename": "unit.pdf"}),
            ),
        ).fetchone()
        assert pub_row is not None
        pub = pub_row[0]
        result_row = connection.execute(
            "INSERT INTO pdf_ingestion.processing_results "
            "(document_id,result_sha256,schema_version,processing_metadata,review_status,quality,page_count) "
            "VALUES (%s,%s,2,'{}','unreviewed',%s,1) RETURNING id",
            (
                doc,
                digest,
                Jsonb(
                    {"issues": [{"page_number": 1, "message": "OCR: проверить единицы измерения."}]}
                ),
            ),
        ).fetchone()
        assert result_row is not None
        result = result_row[0]
        raw = (
            "Ключевая ставка влияет на стоимость финансирования, но условия договора неизвестны. "
            "Прогноз инфляции остаётся неопределённым, данные требуют проверки. Состояние рынка труда требует анализа. "
        ) * 12
        connection.execute("INSERT INTO pdf_ingestion.pages VALUES (%s,1,%s)", (result, raw))
    repository.initialize()
    return repository, CorpusManifest(
        selections=(Selection(processing_result_id=result, publication_id=pub),)
    )


def test_prepare_search_read_provenance_and_idempotency(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, manifest = bank_repository
    corpus = "unit-" + uuid4().hex
    size = repository.prepare(corpus, manifest)
    assert size == repository.prepare(corpus, manifest)
    for limit in (1, 5):
        found = repository.search(
            corpus, FetchRequest(query="ключевые ставки финансирование", limit=limit)
        )
        assert 0 < len(found) <= limit
        assert len({f.id for f in found}) == len(found)
        for fragment in found:
            assert fragment == repository.get_fragment(corpus, fragment.id)
            assert fragment.kind == "bank_context" and fragment.page == 1
            assert "OCR: проверить единицы измерения." in fragment.quality_warnings
            assert "Текст PDF не прошёл ручную проверку." in fragment.quality_warnings
            source = repository.get_source(fragment.source_id)
            assert source.title == "Синтетическая аналитика" and source.published_at is None
            with repository.connect() as connection:
                row = connection.execute(
                    "SELECT p.raw_text,f.start_offset,f.end_offset FROM bank_rag.fragments f "
                    "JOIN bank_rag.sources s USING(source_id) JOIN pdf_ingestion.pages p "
                    "ON p.processing_result_id=s.processing_result_id AND p.page_number=f.page_number "
                    "WHERE f.fragment_id=%s",
                    (fragment.id,),
                ).fetchone()
            assert row and row[0][row[1] : row[2]] == fragment.text
    assert repository.search(corpus, FetchRequest(query="погода на марсианской колонии")) == ()
    with pytest.raises(KeyError):
        repository.get_fragment(corpus, "bankfrag:unknown")
    with pytest.raises(ValueError):
        repository.search(corpus, FetchRequest())
    with pytest.raises(ValueError, match="immutable"):
        repository.prepare(
            corpus, manifest.model_copy(update={"chunking": ChunkSettings(max_chars=600)})
        )


def test_missing_corpus_is_not_empty_relevance(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, _ = bank_repository
    with pytest.raises(SearchUnavailableError):
        repository.search("missing-" + uuid4().hex, FetchRequest(query="ставка"))


@pytest.mark.parametrize("layout_mode", [False, True])
def test_sql_tools_gateway_run_storage_and_http_sources(
    layout_mode: bool,
    bank_repository: tuple[BankRepository, CorpusManifest],
    context: "AgentContext",
    draft: "AnalysisDraft",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Scripted LLM + real SQL: no fabricated financial example published to the app DB."""
    import asyncio
    import json

    import httpx2
    from fastapi.testclient import TestClient

    from agent.bank_rag import PostgresBankTools
    from agent.execution import AnalysisPlan
    from agent.gateway import LangChainGatewayModel
    from agent.generation import InterpretationOutput, ReviewOutput
    from agent.local_run import analyze_prepared
    from agent.settings import GatewaySettings
    from agent.storage import PostgresRunRepository
    from agent.tests.test_gateway import response
    from backend.app import app
    from recommendations.models import SourceRecord

    repository, manifest = bank_repository
    if layout_mode:
        manifest = layout_manifest(repository, manifest)
    corpus = "flow-" + uuid4().hex
    repository.prepare(corpus, manifest)
    tools = PostgresBankTools(repository, corpus)
    context = context.model_copy(update={"audience_role": "finance"})
    plan = AnalysisPlan(
        action="analyze",
        reason="Offline technical scenario",
        hypotheses=draft.hypotheses,
        fetch=FetchRequest(query="ключевая ставка", limit=1),
    )
    calls = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        data = json.loads(json.loads(request.content)["messages"][1]["content"])
        calls.append(data)
        assert data["context"]["audience_role"] == "finance"
        if len(calls) == 1:
            output = plan.model_dump_json()
        elif len(calls) == 2:
            bank = data["context"]["bank_materials"]
            assert bank and bank[0]["kind"] == "bank_context"
            output = InterpretationOutput(
                mechanism=draft.hypotheses[0].mechanism,
                text="Синтетическая проверка интеграции, не финансовый анализ.",
                bank_evidence_ids=(bank[0]["id"],),
            ).model_dump_json()
        else:
            output = ReviewOutput(
                action="finalize", reason="Offline scripted check"
            ).model_dump_json()
        return response(output)

    def factory(settings: GatewaySettings, *, bank_search_available: bool) -> LangChainGatewayModel:
        assert bank_search_available
        return LangChainGatewayModel(
            settings, transport=httpx2.MockTransport(handle), bank_search_available=True
        )

    monkeypatch.setattr("agent.local_run.LangChainGatewayModel", factory)
    dsn = os.environ["BANK_RAG_TEST_DATABASE_URL"]
    runs = PostgresRunRepository(SecretStr(dsn))

    async def execute() -> "RunSnapshot":
        await runs.initialize()
        _, saved = await analyze_prepared(
            GatewaySettings(api_key=SecretStr("sk-offline-test"), usage_dir=tmp_path / "usage"),
            context,
            tmp_path / "runs",
            repository=runs,
            bank_tools=tools,
        )
        assert saved.result.status == "finalized" and saved.result.tool_calls == 1
        loaded = await runs.get(saved.run_id, company_id=context.company.company_id)
        assert loaded == saved.as_snapshot()
        return loaded

    saved = asyncio.run(execute())
    assert len(calls) == 3
    fragment = saved.result.context.bank_materials[0]
    assert fragment == asyncio.run(tools.get_source_fragment(fragment.id))

    def reader(source_id: str) -> "SourceRecord | BankDocument":
        if source_id.startswith("bankpdf:"):
            return repository.get_source(source_id)
        return SourceRecord(
            source_id=source_id,
            kind="news" if source_id == "unit-test-event" else "company_csv",
            title="Синтетический источник",
            text="Технический тест",
        )

    monkeypatch.setattr(
        "backend.app.profile_company", lambda request: (context.company.company_id, "finance")
    )
    monkeypatch.setattr(
        "backend.agent_insights._snapshots",
        lambda company_id: [saved] if company_id == context.company.company_id else [],
    )
    monkeypatch.setattr("backend.agent_insights._reader", lambda: reader)
    with TestClient(app) as client:
        result = client.get("/api/insights/" + str(saved.run_id), params={"directionId": "finance"})
        assert result.status_code == 200
        from backend.agent_insights import project_snapshot

        bundle = project_snapshot(saved, "finance", reader)
        assert bundle is not None
        pdf = next(s for s in bundle.sources if s.excerpt == fragment.text)
        impact = next(s for s in result.json()["sections"] if s["id"] == "impact")
        assert impact["evidence"]["url"] == "/sources/" + pdf.id
        source = client.get("/api/sources/" + pdf.id)
        assert source.status_code == 200 and source.json()["excerpt"] == fragment.text
        assert source.json()["page"] == fragment.page
        assert source.json()["qualityWarnings"]
        if layout_mode:
            assert fragment.origin is not None
            assert source.json()["region"]["bbox"] == list(fragment.origin.bbox)
        else:
            assert "region" not in source.json()
        assert (
            client.get(
                "/api/insights/" + str(saved.run_id), params={"directionId": "risk"}
            ).status_code
            == 404
        )
        assert (
            next(s for s in result.json()["sections"] if s["id"] == "bankPosition")["body"] is None
        )


def test_missing_fts_index_is_a_storage_error(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, manifest = bank_repository
    corpus = "index-" + uuid4().hex
    repository.prepare(corpus, manifest)
    with repository.connect() as connection:
        connection.execute("DROP INDEX bank_rag.bank_rag_fragments_fts")
    try:
        with pytest.raises(SearchUnavailableError):
            repository.search(corpus, FetchRequest(query="ставка"))
    finally:
        repository.initialize()


def test_product_not_mentioned_in_corpus_is_not_replaced_with_generic_rate_text(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, manifest = bank_repository
    corpus = "product-" + uuid4().hex
    repository.prepare(corpus, manifest)
    # The fixture contains rates/financing, but no leasing. Generic lexical hits are not enough.
    assert (
        repository.search(corpus, FetchRequest(query="ключевая ставка лизинговое финансирование"))
        == ()
    )


def test_russian_irregular_market_forms_are_equivalent(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, manifest = bank_repository
    corpus = "morph-" + uuid4().hex
    repository.prepare(corpus, manifest)
    nominative = repository.search(corpus, FetchRequest(query="рынок труда"))
    genitive = repository.search(corpus, FetchRequest(query="состояние рынка труда"))
    assert nominative and genitive
    assert {f.id for f in nominative} & {f.id for f in genitive}


def test_top_k_keeps_eligible_context_with_lower_lexical_coverage(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, manifest = bank_repository
    with repository.connect() as connection:
        connection.execute(
            "UPDATE pdf_ingestion.pages SET raw_text='Маржа банка неизвестна. ' || raw_text "
            "WHERE processing_result_id=%s",
            (manifest.selections[0].processing_result_id,),
        )
    corpus = "coverage-" + uuid4().hex
    repository.prepare(corpus, manifest)
    found = repository.search(corpus, FetchRequest(query="ключевая ставка маржа", limit=5))
    assert len(found) >= 2
    assert "Маржа" in found[0].text
    assert any("Маржа" not in fragment.text for fragment in found)
    assert len(found) <= 5


def layout_manifest(repository: BankRepository, manifest: CorpusManifest) -> CorpusManifest:
    from agent.bank_rag.layouts import canonical_layout_hash
    from agent.tests.test_layout_corpus import synthetic_layout

    selection = manifest.selections[0]
    with repository.connect() as connection:
        connection.execute(
            Path("pdf_ingestion/src/alfa_pdf_ingestion/sql/002_layout.sql").read_text()
        )
        row = connection.execute(
            "SELECT d.source_sha256,r.result_sha256,p.raw_text FROM pdf_ingestion.processing_results r JOIN pdf_ingestion.documents d ON d.id=r.document_id JOIN pdf_ingestion.pages p ON p.processing_result_id=r.id WHERE r.id=%s AND p.page_number=1",
            (selection.processing_result_id,),
        ).fetchone()
        assert row is not None
        data = synthetic_layout(row[2], row[0], row[1]).model_dump(mode="json")
        inserted = connection.execute(
            "INSERT INTO pdf_ingestion.layout_results(processing_result_id,layout_sha256,profile_sha256,payload) VALUES (%s,%s,%s,%s) RETURNING id",
            (selection.processing_result_id, canonical_layout_hash(data), "0" * 64, Jsonb(data)),
        ).fetchone()
        assert inserted is not None
    return CorpusManifest(
        chunking=ChunkSettings(version="layout-blocks-v1"),
        selections=(
            Selection(
                processing_result_id=selection.processing_result_id,
                publication_id=selection.publication_id,
                layout_result_id=inserted[0],
                text_regions=(
                    TextRegion(
                        page=1, block_ids=("b0", "b1"), review_note="Synthetic reviewed prose"
                    ),
                ),
            ),
        ),
    )


def test_new_layout_corpus_does_not_mutate_legacy_and_rejects_table(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, old = bank_repository
    legacy = "old-" + uuid4().hex
    repository.prepare(legacy, old)
    before = repository.search(legacy, FetchRequest(query="ключевая ставка"))
    manifest = layout_manifest(repository, old)
    corpus = "new-" + uuid4().hex
    assert repository.prepare(corpus, manifest) == 1
    assert repository.prepare(corpus, manifest) == 1
    current = repository.search(corpus, FetchRequest(query="ключевая ставка"))
    assert current and current[0].origin is not None
    assert before == repository.search(legacy, FetchRequest(query="ключевая ставка"))
    assert before[0].origin is None and before[0].id != current[0].id
    region = manifest.selections[0].text_regions[0]
    changed = manifest.model_copy(
        update={
            "selections": (
                manifest.selections[0].model_copy(
                    update={"text_regions": (region.model_copy(update={"review_note": "changed"}),)}
                ),
            )
        }
    )
    with pytest.raises(ValueError, match="immutable"):
        repository.prepare(corpus, changed)


def test_explicit_period_filters_before_candidate_limit_and_ignores_publication_date(
    bank_repository: tuple[BankRepository, CorpusManifest],
) -> None:
    repository, manifest = bank_repository
    corpus = "periods-" + uuid4().hex
    repository.prepare(corpus, manifest)
    source = repository.corpus_fragments(corpus)[0].source_id
    texts = ["Прогноз ключевой ставки на конец 2027 года: 12%. " * 4 for _ in range(8)]
    texts += ["Прогноз ставки в 2030 году неизвестен.", "Прогноз ставки 4К26 неизвестен."]
    with repository.connect() as connection:
        for number, text in enumerate(texts):
            from agent.contracts import SourceFragment

            fragment = SourceFragment(
                id=f"period:{corpus}:{number}",
                source_id=source,
                kind="bank_context",
                text=text,
                published_at=date(2030, 1, 1),
            )
            connection.execute(
                "INSERT INTO bank_rag.fragments(fragment_id,source_id,page_number,start_offset,end_offset,fragment,review_status,search_text) VALUES (%s,%s,1,0,%s,%s,'unreviewed',%s)",
                (fragment.id, source, len(text), Jsonb(fragment.model_dump(mode="json")), text),
            )
            connection.execute(
                "INSERT INTO bank_rag.memberships VALUES (%s,%s)", (corpus, fragment.id)
            )
    found = repository.search(
        corpus, FetchRequest(query="Прогноз ставки на конец 2030 года", limit=1)
    )
    assert len(found) == 1 and found[0].text == texts[-2]
    assert repository.search(corpus, FetchRequest(query="Прогноз ставки 2031")) == ()
    quarters = repository.search(corpus, FetchRequest(query="Прогноз ставки 4К2026"))
    assert len(quarters) == 1 and quarters[0].text == texts[-1]
    assert repository.search(corpus, FetchRequest(query="Прогноз ставки 3К26")) == ()
    with pytest.raises(ValueError, match="experiment limit"):
        repository.corpus_fragments(corpus, max_fragments=1)
