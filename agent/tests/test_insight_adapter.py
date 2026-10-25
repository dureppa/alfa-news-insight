"""UI projection tests without gateway, database or ML changes."""

from datetime import date

import pytest

from agent.contracts import AudienceRole, SourceFragment
from agent.execution import RunError, RunResult
from agent.run_records import RunSnapshot
from backend.agent_adapter import InsightExport, SourceMetadata, completed_run_to_insight
from backend.models import Insight

pytest_plugins = ["agent.tests.test_storage"]


def catalogue(snapshot: RunSnapshot) -> dict[str, SourceMetadata]:
    context = snapshot.result.context
    return {
        f.source_id: SourceMetadata(
            source_id=f.source_id,
            title=f.source_id,
            kind="news" if f.kind == "event_fact" else "company_csv",
            published_at=date(2026, 10, 21),
            url="https://example.com/news" if f.kind == "event_fact" else None,
        )
        for f in (*context.company.facts, *context.event.facts)
    }


def export(snapshot: RunSnapshot) -> InsightExport:
    return completed_run_to_insight(
        snapshot,
        company_id=snapshot.input_context.company.company_id,
        audience_role=snapshot.input_context.audience_role,
        news_source_id=snapshot.input_context.event.facts[0].source_id,
        sources=catalogue(snapshot),
    )


def test_real_ui_contract_and_fragment_only_sources(snapshot: RunSnapshot) -> None:
    bundle = export(snapshot)
    assert (
        Insight.model_validate_json(bundle.insight.model_dump_json(by_alias=True)) == bundle.insight
    )
    assert bundle.insight.id == str(snapshot.run_id)
    fields = {field.id: field.value for field in bundle.insight.fields}
    assert fields["impactKind"] == "watch"
    assert "happenedAt" not in fields  # Publication must not become occurrence.
    sections = {section.id: section for section in bundle.insight.sections}
    assert sections["bankPosition"].body is None
    assert not bundle.insight.followups
    assert sections["whatHappened"].evidence is not None
    assert sections["whatHappened"].evidence.published_at == "2026-10-21"
    assert len(bundle.sources) == 2
    assert {source.excerpt for source in bundle.sources} == {
        f.text for f in (*snapshot.input_context.company.facts, *snapshot.input_context.event.facts)
    }
    ids = {source.id for source in bundle.sources}
    assert all(binding.document_id in ids for binding in bundle.bindings)
    assert sections["whatHappened"].evidence.url is not None
    assert sections["whatHappened"].evidence.url.removeprefix("/sources/") in ids


@pytest.mark.parametrize(
    ("company", "role"), [("other-company", None), ("test-company", "finance")]
)
def test_reject_foreign_company_or_role(
    snapshot: RunSnapshot, company: str, role: AudienceRole | None
) -> None:
    with pytest.raises(ValueError, match="company and audience"):
        completed_run_to_insight(
            snapshot,
            company_id=company,
            audience_role=role,
            news_source_id=snapshot.input_context.event.facts[0].source_id,
            sources=catalogue(snapshot),
        )


def test_failed_run_is_not_a_partial_card(snapshot: RunSnapshot) -> None:
    result = RunResult(
        status="failed",
        context=snapshot.input_context,
        trace=(),
        model_calls=1,
        tool_calls=0,
        correction_used=False,
        elapsed_ms=1,
        error=RunError(code="timeout", stage="VERIFY", operation="verify", message="Test"),
    )
    with pytest.raises(ValueError, match="finalized"):
        export(snapshot.model_copy(update={"result": result}))


def test_unknown_metadata_is_not_invented(snapshot: RunSnapshot) -> None:
    with pytest.raises(ValueError, match="metadata"):
        completed_run_to_insight(
            snapshot,
            company_id="test-company",
            audience_role=None,
            news_source_id=snapshot.input_context.event.facts[0].source_id,
            sources={},
        )
    sources = catalogue(snapshot)
    del sources[snapshot.input_context.company.facts[0].source_id]
    with pytest.raises(ValueError, match="Metadata"):
        completed_run_to_insight(
            snapshot,
            company_id="test-company",
            audience_role=None,
            news_source_id=snapshot.input_context.event.facts[0].source_id,
            sources=sources,
        )


def test_unrelated_bank_context_is_not_exposed(snapshot: RunSnapshot) -> None:
    fragment = SourceFragment(
        id="unrelated", source_id="pdf", kind="bank_context", text="Not cited"
    )
    context = snapshot.result.context.model_copy(update={"bank_materials": (fragment,)})
    updated = snapshot.model_copy(
        update={"result": snapshot.result.model_copy(update={"context": context})}
    )
    assert all(source.excerpt != fragment.text for source in export(updated).sources)


def test_grounding_is_rechecked_not_trusted_from_saved_flag(snapshot: RunSnapshot) -> None:
    draft = snapshot.result.draft
    assert draft is not None
    claim = draft.claims[0]
    wrong = claim.citations[0].model_copy(update={"quote": "Not in source"})
    changed = draft.model_copy(
        update={"claims": (claim.model_copy(update={"citations": (wrong,)}), *draft.claims[1:])}
    )
    with pytest.raises(ValueError, match="grounded"):
        export(
            snapshot.model_copy(
                update={"result": snapshot.result.model_copy(update={"draft": changed})}
            )
        )


def test_export_is_deterministic(snapshot: RunSnapshot) -> None:
    assert export(snapshot) == export(snapshot)


def test_actionable_checks_preserve_raw_gaps_sources_and_saved_draft(snapshot: RunSnapshot) -> None:
    original = snapshot.model_dump_json()
    draft = snapshot.result.draft
    assert draft is not None
    hypothesis = draft.hypotheses[0].model_copy(
        update={
            "mechanism": "Стоимость финансирования может зависеть от условий пересмотра ставки.",
            "missing_company_fields": (
                "profile_as_of",
                "тип ставки и дата пересмотра",
                "revenue_unit",
                "unknown_code",
            ),
        }
    )
    updated = snapshot.model_copy(
        update={
            "result": snapshot.result.model_copy(
                update={
                    "draft": draft.model_copy(update={"hypotheses": (hypothesis,)}),
                }
            ),
        }
    )
    unchanged = updated.model_dump_json()
    bundle = export(updated)
    sections = {s.id: s for s in bundle.insight.sections}
    assert sections["checkNext"].body is not None
    assert sections["checkNext"].body.startswith("1. Если есть действующий договор")
    assert sections["limitations"].body is not None
    for gap in hypothesis.missing_company_fields:
        assert gap not in sections["checkNext"].body
    assert "тип ставки и дата пересмотра" in sections["limitations"].body
    assert "когда обновлялись сведения" in sections["limitations"].body
    assert "в каких единицах указана выручка" in sections["limitations"].body
    assert "Не удалось уточнить один из параметров" in sections["limitations"].body
    assert "profile_as_of" not in sections["limitations"].body
    assert bundle.sources == export(snapshot).sources
    assert bundle.bindings == export(snapshot).bindings
    assert updated.model_dump_json() == unchanged
    assert snapshot.model_dump_json() == original


def test_client_labels_never_rewrite_raw_sources_or_bank_position(snapshot: RunSnapshot) -> None:
    from agent.contracts import Citation, Claim

    context = snapshot.result.context
    draft = snapshot.result.draft
    assert draft is not None
    raw = "CL_PRODUCT_LEA_MARK: 1.0"
    fact = context.company.facts[0].model_copy(update={"text": raw})
    company = context.company.model_copy(update={"facts": (fact,)})
    bank = SourceFragment(id="bank", source_id="pdf", kind="bank_position", text=raw)
    context = context.model_copy(update={"company": company, "bank_materials": (bank,)})
    claims = [
        claim.model_copy(
            update={
                "text": raw if claim.kind == "interpretation" else claim.text,
                "citations": tuple(
                    citation.model_copy(update={"quote": raw})
                    if citation.evidence_id == fact.id
                    else citation
                    for citation in claim.citations
                ),
            }
        )
        for claim in draft.claims
    ]
    claims.append(
        Claim(
            id="bank-claim",
            kind="bank_position",
            text=raw,
            citations=(Citation(evidence_id=bank.id, quote=raw),),
        ),
    )
    updated = snapshot.model_copy(
        update={
            "result": snapshot.result.model_copy(
                update={
                    "context": context,
                    "draft": draft.model_copy(update={"claims": tuple(claims)}),
                }
            )
        }
    )
    sources = catalogue(updated) | {
        "pdf": SourceMetadata(source_id="pdf", title="Позиция банка", kind="bank_document")
    }
    original = updated.model_dump_json()
    bundle = completed_run_to_insight(
        updated,
        company_id=context.company.company_id,
        audience_role=context.audience_role,
        news_source_id=context.event.facts[0].source_id,
        sources=sources,
    )
    sections = {section.id: section for section in bundle.insight.sections}
    assert sections["whyCompany"].body == "наличие лизинговых продуктов: отмечено в данных"
    assert sections["bankPosition"].body == raw
    assert any(source.excerpt == raw for source in bundle.sources)
    assert updated.model_dump_json() == original


@pytest.mark.parametrize("headline_first", [True, False])
def test_cited_headline_replaces_concatenated_event_spans_without_mutating_run(
    snapshot: RunSnapshot, headline_first: bool
) -> None:
    from agent.contracts import Citation

    context = snapshot.result.context
    draft = snapshot.result.draft
    assert draft is not None
    original_fact = context.event.facts[0]
    headline = "Банк России сохранил ключевую ставку на\u00a0уровне 14,00% годовых"
    title_fact = original_fact.model_copy(update={"text": headline})
    partial = original_fact.model_copy(
        update={"id": "partial-event", "text": "Совет директоров принял решение сохранить"}
    )
    facts = (title_fact, partial) if headline_first else (partial, title_fact)
    claims = tuple(
        claim.model_copy(
            update={
                "text": "\n".join(f.text for f in facts),
                "citations": tuple(Citation(evidence_id=f.id, quote=f.text) for f in facts),
            }
        )
        if claim.kind == "event_fact"
        else claim.model_copy(
            update={
                "citations": tuple(
                    c.model_copy(update={"quote": headline})
                    if c.evidence_id == original_fact.id
                    else c
                    for c in claim.citations
                )
            }
        )
        for claim in draft.claims
    )
    updated = snapshot.model_copy(
        update={
            "result": snapshot.result.model_copy(
                update={
                    "context": context.model_copy(
                        update={"event": context.event.model_copy(update={"facts": facts})}
                    ),
                    "draft": draft.model_copy(update={"claims": claims}),
                }
            )
        }
    )
    sources = catalogue(updated)
    sources[original_fact.source_id] = sources[original_fact.source_id].model_copy(
        update={"title": headline.replace("\u00a0", " ")}
    )
    before = updated.model_dump_json()
    bundle = completed_run_to_insight(
        updated,
        company_id=context.company.company_id,
        audience_role=context.audience_role,
        news_source_id=original_fact.source_id,
        sources=sources,
    )
    section = next(s for s in bundle.insight.sections if s.id == "whatHappened")
    assert section.body == headline
    assert section.evidence is not None
    linked = next(s for s in bundle.sources if section.evidence.url == f"/sources/{s.id}")
    assert linked.excerpt == headline
    assert partial.text in {s.excerpt for s in bundle.sources}
    assert updated.model_dump_json() == before


def test_uncited_headline_is_not_used_as_a_verified_event(snapshot: RunSnapshot) -> None:
    bundle = export(snapshot)
    draft = snapshot.result.draft
    assert draft is not None
    expected = "\n\n".join(c.text for c in draft.claims if c.kind == "event_fact")
    assert next(s for s in bundle.insight.sections if s.id == "whatHappened").body == expected


def test_evidence_labels_are_readable_while_source_documents_stay_unchanged(
    snapshot: RunSnapshot,
) -> None:
    bundle = export(snapshot)
    sections = {s.id: s for s in bundle.insight.sections}
    assert sections["whatHappened"].evidence is not None
    assert sections["whatHappened"].evidence.label == "Источник события"
    assert sections["whyCompany"].evidence is not None
    assert sections["whyCompany"].evidence.label == "Сведения о компании"
    assert {s.title for s in bundle.sources} == {s.title for s in catalogue(snapshot).values()}


@pytest.mark.parametrize("date_in_metadata", [True, False])
def test_bank_evidence_predating_event_is_labelled_without_changing_source(
    snapshot: RunSnapshot, date_in_metadata: bool
) -> None:
    from agent.contracts import Citation, Claim

    context = snapshot.result.context
    draft = snapshot.result.draft
    assert draft is not None
    published = date(2026, 9, 11)
    raw = "Исторический обзор банка."
    fragment = SourceFragment(
        id="bank:historical",
        source_id="historical-pdf",
        kind="bank_position",
        text=raw,
        page=1,
        published_at=None if date_in_metadata else published,
    )
    context = context.model_copy(
        update={
            "bank_materials": (fragment,),
            "event": context.event.model_copy(update={"occurred_at": date(2026, 10, 23)}),
        }
    )
    claim = Claim(
        id="historical-claim",
        kind="bank_position",
        text=raw,
        citations=(Citation(evidence_id=fragment.id, quote=raw),),
    )
    updated = snapshot.model_copy(
        update={
            "result": snapshot.result.model_copy(
                update={
                    "context": context,
                    "draft": draft.model_copy(update={"claims": (*draft.claims, claim)}),
                }
            )
        }
    )
    sources = catalogue(updated) | {
        fragment.source_id: SourceMetadata(
            source_id=fragment.source_id,
            title="Bank_11092026.pdf",
            kind="bank_document",
            published_at=published if date_in_metadata else None,
        )
    }
    bundle = completed_run_to_insight(
        updated,
        company_id=context.company.company_id,
        audience_role=context.audience_role,
        news_source_id=context.event.facts[0].source_id,
        sources=sources,
    )
    section = next(s for s in bundle.insight.sections if s.id == "bankPosition")
    assert section.body == raw and section.evidence is not None
    assert section.evidence.label == "Банковская аналитика до события"
    assert section.evidence.published_at == "2026-09-11"
    assert any(s.title == "Bank_11092026.pdf" and s.excerpt == raw for s in bundle.sources)


def test_previously_finalized_unsupported_guarantee_is_not_published(snapshot: RunSnapshot) -> None:
    from agent.tests.test_publication_checks import counterexample

    context, draft = counterexample()
    archived = snapshot.model_copy(
        update={
            "input_context": context,
            "result": snapshot.result.model_copy(update={"context": context, "draft": draft}),
        }
    )
    with pytest.raises(ValueError, match="grounded"):
        export(archived)
