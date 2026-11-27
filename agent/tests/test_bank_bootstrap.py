"""Startup uses no bundled bank materials and fails closed for an invalid corpus."""

from unittest.mock import Mock

import pytest

from agent.bank_rag import bootstrap
from agent.bank_rag.models import SearchUnavailableError


@pytest.mark.parametrize("value", [None, "", "   "])
def test_disabled_corpus_never_connects(value: str | None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BANK_RAG_CORPUS", raising=False)
    if value is not None:
        monkeypatch.setenv("BANK_RAG_CORPUS", value)
    repository = Mock(side_effect=AssertionError("Must not connect"))
    monkeypatch.setattr(bootstrap, "BankRepository", repository)
    assert bootstrap.main() == 0
    repository.assert_not_called()


def test_existing_corpus_is_checked_without_import(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BANK_RAG_CORPUS", "private-test-corpus")
    monkeypatch.setattr(bootstrap, "bank_database_url", lambda _: "unused-test-dsn")
    repository = Mock()
    monkeypatch.setattr(bootstrap, "BankRepository", lambda _: repository)
    assert bootstrap.main() == 0
    repository.check_ready.assert_called_once_with("private-test-corpus")
    repository.prepare.assert_not_called()
    repository.check_ready.side_effect = SearchUnavailableError("missing")
    assert bootstrap.main() == 1
