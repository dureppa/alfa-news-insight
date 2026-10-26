"""Trusted external source URLs and grounded quotes in the website adapter."""

import pytest

from agent.run_records import RunSnapshot
from backend.agent_adapter import SourceMetadata, completed_run_to_insight
from backend.source_links import public_source_url, publication_name

pytest_plugins = ["agent.tests.conftest", "agent.tests.test_storage"]


@pytest.mark.parametrize(
    "url",
    [
        "https://www.interfax.ru/business/123#details",
        "http://cbr.ru/news/?id=123",
        "https://example.org/article?lang=ru#:~:text=exact%20quote",
    ],
)
def test_source_url_preserves_the_exact_stored_address(url: str) -> None:
    assert public_source_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        None,
        "",
        "javascript:alert(1)",
        "//evil.example",
        "file:///tmp/a",
        "https://user:secret@example.com/a",
        "https://[broken",
        "https://example.com:wrong/a",
        "https://example.com/line\nnext",
        "https://example.com\\path",
    ],
)
def test_invalid_source_addresses_are_not_exposed(url: str | None) -> None:
    assert public_source_url(url) is None


def test_publisher_names_follow_source_domains_without_inventing_a_bank() -> None:
    assert publication_name("https://www.interfax.ru/business/123") == "Интерфакс"
    assert publication_name("https://cbr.ru/news/?id=123") == "Банк России"
    assert publication_name("https://other.example/article") == "other.example"
    assert publication_name("https://www.retail.ru/news/unit/") == "Retail.ru"
    assert publication_name(None) == "Источник"


@pytest.mark.parametrize("pdf", [False, True])
def test_adapter_exports_actual_citation_and_public_metadata(
    snapshot: RunSnapshot, pdf: bool
) -> None:
    original = snapshot.model_dump_json()
    context = snapshot.result.context
    sources = {
        fact.source_id: SourceMetadata(
            source_id=fact.source_id,
            title=fact.source_id,
            kind="news" if fact.kind == "event_fact" else "company_csv",
            url="https://www.interfax.ru/business/123#details"
            if fact.kind == "event_fact"
            else "https://private.example/company",
            is_pdf=pdf if fact.kind == "event_fact" else False,
        )
        for fact in (*context.event.facts, *context.company.facts)
    }
    bundle = completed_run_to_insight(
        snapshot,
        company_id=context.company.company_id,
        audience_role=context.audience_role,
        news_source_id=context.event.facts[0].source_id,
        sources=sources,
    )
    draft = snapshot.result.draft
    assert draft is not None
    claim = next(claim for claim in draft.claims if claim.kind == "event_fact")
    evidence = next(
        section.evidence for section in bundle.insight.sections if section.id == "whatHappened"
    )
    assert evidence is not None
    assert evidence.quote == claim.citations[0].quote
    assert evidence.url is not None and evidence.url.startswith("/sources/agent-")
    assert evidence.original_url == (
        None if pdf else "https://www.interfax.ru/business/123#details"
    )
    assert evidence.source_name == (None if pdf else "Интерфакс")
    company = next(
        section.evidence for section in bundle.insight.sections if section.id == "whyCompany"
    )
    assert company is not None
    assert company.quote is not None and company.original_url is None
    assert not any(
        document.original_url == "https://private.example/company" for document in bundle.sources
    )
    event_doc = next(
        document for document in bundle.sources if "/sources/" + document.id == evidence.url
    )
    assert event_doc.original_url == "https://www.interfax.ru/business/123#details"
    assert snapshot.model_dump_json() == original
