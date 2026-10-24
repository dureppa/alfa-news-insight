"""Offline chunk provenance and tool execution; no LLM or OCR."""

import asyncio
from pathlib import Path
from unittest.mock import Mock

import pytest

from agent.bank_rag import PostgresBankTools, configured_bank_tools
from agent.bank_rag.chunking import search_text, split_page
from agent.bank_rag.models import BankDocument, ChunkSettings, SearchUnavailableError
from agent.bank_rag.storage import BankRepository
from agent.contracts import AgentContext
from agent.execution import FetchRequest


def test_exact_substrings_stable_ids_and_separate_search_text() -> None:
    source = BankDocument(source_id="bankpdf:test", title="Проверка источника")
    raw = (
        "  Денежно-\nкредитная политика может измениться; влияние на договор неизвестно.\n"
        " Числа 1,0 и 14,0% не исправляются.\n\n"
    ) * 40
    settings = ChunkSettings(max_chars=600)
    chunks = split_page(
        raw,
        source=source,
        page=2,
        settings=settings,
        review_status="unreviewed",
        warnings=("Числа требуют проверки.",),
    )
    assert len(chunks) > 1
    assert (
        split_page(
            raw,
            source=source,
            page=2,
            settings=settings,
            review_status="unreviewed",
            warnings=("Числа требуют проверки.",),
        )
        == chunks
    )
    assert len({c.fragment.id for c in chunks}) == len(chunks)
    for chunk in chunks:
        f = chunk.fragment
        assert raw[chunk.start : chunk.end] == f.text
        assert len(f.text) <= settings.max_chars
        assert f.kind == "bank_context" and f.page == 2 and f.published_at is None
        assert f.quality_warnings == ("Числа требуют проверки.",)
        assert chunk.review_status == "unreviewed"
    assert "Денежнокредитная" in search_text(raw) and "Денежно-\nкредитная" in raw
    other = split_page(
        raw, source=source, page=3, settings=settings, review_status="unreviewed", warnings=()
    )
    assert {c.fragment.id for c in chunks}.isdisjoint(c.fragment.id for c in other)


def test_empty_charts_and_numeric_rows_are_not_approved() -> None:
    source = BankDocument(source_id="bankpdf:test", title="Числа")
    assert (
        split_page(
            " 1 2 3 4 \n",
            source=source,
            page=1,
            settings=ChunkSettings(),
            review_status="unreviewed",
            warnings=(),
        )
        == ()
    )
    raw = "Контекст таблицы: единицы и период нужно проверить. " * 5 + "\n2024 2025 2026 14.0"
    chunks = split_page(
        raw,
        source=source,
        page=1,
        settings=ChunkSettings(),
        review_status="unreviewed",
        warnings=(),
    )
    assert chunks and any("таблица" in w for w in chunks[0].fragment.quality_warnings)


def test_disabled_configuration_does_not_need_database_or_key() -> None:
    assert configured_bank_tools({}) is None
    with pytest.raises(SearchUnavailableError):
        configured_bank_tools({"BANK_RAG_CORPUS": "missing"})


def test_async_tools_use_worker_thread_and_do_not_hide_storage_failure() -> None:
    import threading

    repository = Mock(spec=BankRepository)
    original_thread = threading.get_ident()

    def fail(*_args: object) -> None:
        assert threading.get_ident() != original_thread
        raise SearchUnavailableError("Offline failure")

    repository.search.side_effect = fail
    tools = PostgresBankTools(repository, "unit-corpus")
    with pytest.raises(SearchUnavailableError):
        asyncio.run(tools.search_bank_materials(FetchRequest(query="Проверка")))


def test_cli_has_no_gateway_dependency(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from agent.bank_rag.__main__ import main

    assert (
        main(
            [
                "search",
                "--corpus",
                "x",
                "--query",
                "ставка",
                "--env-file",
                str(tmp_path / "missing"),
            ]
        )
        == 1
    )
    assert "LLM не вызывалась" in capsys.readouterr().out


def test_enabled_but_unavailable_corpus_stops_before_gateway(
    context: "AgentContext",
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from unittest.mock import AsyncMock

    from agent.__main__ import main

    path = tmp_path / "context.json"
    path.write_text(context.model_dump_json())
    tools = Mock()
    tools.check_ready = AsyncMock(side_effect=SearchUnavailableError("missing"))
    monkeypatch.setenv("ALFA_LLM_API_KEY", "sk-offline-test")
    monkeypatch.setattr("agent.__main__.configured_bank_tools", lambda values: tools)

    def fail(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("No model should be constructed")

    monkeypatch.setattr("agent.local_run.LangChainGatewayModel", fail)
    assert (
        main(["analyze", "--context-file", str(path), "--output-dir", str(tmp_path / "runs")]) == 1
    )
    assert "Банковский поиск недоступен" in capsys.readouterr().err
    assert not list((tmp_path / "runs").glob("*.json"))


def test_explicit_product_is_a_search_constraint_not_a_company_fact() -> None:
    from agent.bank_rag.chunking import product_anchor

    assert product_anchor("Стоимость лизингового финансирования") == "лизинг:*"
    assert product_anchor("доходность депозитов и вкладов") == "(депозит:* | вклад:*)"
    assert product_anchor("ключевая ставка ЦБ") is None
