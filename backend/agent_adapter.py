"""Pure projection of a scoped, finalized run into the existing UI contract.

No model, database, retrieval, publication or inferred risk classification.
"""

import hashlib
from collections.abc import Mapping
from datetime import date
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import field_validator

from agent.contracts import AgentModel, AudienceRole, Citation, NonBlank
from agent.publication_checks import publication_checks
from agent.run_records import RunSnapshot
from backend.agent_checks import hypothesis_checks
from backend.agent_copy import client_analysis_block, client_limitations
from backend.models import CardField, Evidence, Insight, Section, SourceDocument, SourceRegion
from backend.source_links import public_source_url, publication_name


class SourceMetadata(AgentModel):
    """Trusted source catalogue entry, resolved by the caller, never by LLM."""

    source_id: NonBlank
    title: NonBlank
    kind: Literal["news", "company_csv", "bank_document"]
    published_at: date | None = None
    url: str | None = None
    is_pdf: bool = False

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: str | None) -> str | None:
        if value is not None and public_source_url(value) is None:
            raise ValueError("Source URL must be HTTP(S) without credentials")
        return value


class SourceBinding(AgentModel):
    document_id: NonBlank
    evidence_id: NonBlank
    source_id: NonBlank
    original_url: str | None = None


class InsightExport(AgentModel):
    """Internal handoff bundle, not a replacement HTTP response schema."""

    run_id: UUID
    company_id: NonBlank
    audience_role: AudienceRole | None
    insight: Insight
    sources: tuple[SourceDocument, ...]
    bindings: tuple[SourceBinding, ...]


def completed_run_to_insight(
    snapshot: RunSnapshot,
    *,
    company_id: str,
    audience_role: AudienceRole | None,
    news_source_id: str,
    sources: Mapping[str, SourceMetadata],
) -> InsightExport:
    """Caller must authorize company/role; the adapter checks the exact scope again."""
    context = snapshot.result.context
    if company_id != context.company.company_id or audience_role != context.audience_role:
        raise ValueError("Run does not belong to the requested company and audience role")
    result = snapshot.result
    draft = result.draft
    if (
        result.status != "finalized"
        or draft is None
        or not publication_checks(context, draft).passed
    ):
        raise ValueError("Only finalized, grounded runs can become insights")
    fragments = {
        f.id: f for f in (*context.company.facts, *context.event.facts, *context.bank_materials)
    }
    if news_source_id not in {f.source_id for f in context.event.facts}:
        raise ValueError("News source does not belong to the event")
    news = sources.get(news_source_id)
    if news is None or news.kind != "news" or news.source_id != news_source_id:
        raise ValueError("Trusted news metadata is required")
    documents: dict[str, SourceDocument] = {}
    bindings: list[SourceBinding] = []
    for claim in draft.claims:
        for citation in claim.citations:
            fragment = fragments[citation.evidence_id]
            if fragment.id in documents or fragment.kind == "company_fact":
                # Private facts remain in the run audit; public projection needs no CSV read.
                continue
            metadata = sources.get(fragment.source_id)
            if metadata is None or metadata.source_id != fragment.source_id:
                raise ValueError("Metadata is missing for a cited source")
            expected = "news" if fragment.kind == "event_fact" else "bank_document"
            if metadata.kind != expected:
                raise ValueError("Source metadata kind conflicts with cited evidence")
            key = "agent-" + hashlib.sha256(f"{snapshot.run_id}:{fragment.id}".encode()).hexdigest()
            published_at = metadata.published_at or fragment.published_at
            documents[fragment.id] = SourceDocument(
                id=key,
                title=metadata.title,
                published_at=published_at.isoformat() if published_at else None,
                page=fragment.page,
                excerpt=fragment.text,
                original_url=metadata.url if metadata.kind != "company_csv" else None,
                quality_warnings=fragment.quality_warnings,
                region=SourceRegion(
                    bbox=fragment.origin.bbox,
                    page_width=fragment.origin.page_width,
                    page_height=fragment.origin.page_height,
                )
                if fragment.origin
                else None,
            )
            bindings.append(
                SourceBinding(
                    document_id=key,
                    evidence_id=fragment.id,
                    source_id=fragment.source_id,
                    original_url=metadata.url,
                )
            )

    def evidence_label(fragment_id: str) -> str:
        fragment = fragments[fragment_id]
        if fragment.kind == "company_fact":
            return "Сведения о компании"
        if fragment.kind == "event_fact":
            return "Источник события"
        published_at = sources[fragment.source_id].published_at or fragment.published_at
        if (
            published_at is not None
            and context.event.occurred_at is not None
            and published_at < context.event.occurred_at
        ):
            return "Банковская аналитика до события"
        title = documents[fragment_id].title
        return "Банковский обзор" if title.casefold().endswith(".pdf") else title

    def citation_evidence(citation: Citation) -> Evidence | None:
        fragment = fragments[citation.evidence_id]
        if fragment.kind == "company_fact":
            return None
        metadata = sources[fragment.source_id]
        document = documents[citation.evidence_id]
        pdf = (
            metadata.is_pdf
            or fragment.page is not None
            or fragment.origin is not None
            or urlsplit(metadata.url or "").path.lower().endswith(".pdf")
        )
        original_url = metadata.url if metadata.kind == "news" and not pdf else None
        return Evidence(
            label=evidence_label(citation.evidence_id),
            published_at=document.published_at,
            page=document.page,
            url=f"/sources/{document.id}",
            original_url=original_url,
            source_name=publication_name(original_url) if original_url else None,
            quote=citation.quote,
        )

    def evidence(kind: str, *, prefer_bank: bool = False) -> Evidence | None:
        claim = next((claim for claim in draft.claims if claim.kind == kind), None)
        if claim is None:
            return None
        public_citations = tuple(
            c for c in claim.citations if fragments[c.evidence_id].kind != "company_fact"
        )
        if not public_citations:
            return None
        citation = public_citations[0]
        if prefer_bank:
            citation = next(
                (
                    c
                    for c in public_citations
                    if fragments[c.evidence_id].kind in {"bank_context", "bank_position"}
                ),
                citation,
            )
        return citation_evidence(citation)

    def text(kind: str) -> str | None:
        claims = [claim.text for claim in draft.claims if claim.kind == kind]
        return "\n\n".join(claims) if claims else None

    # Evidence fragments may be title/date/action spans, not finished sentences.
    # Use an already-cited headline as the short event description when possible;
    # never complete a partial quote or rewrite the archived factual claim.
    headline_citation = next(
        (
            citation
            for claim in draft.claims
            if claim.kind == "event_fact"
            for citation in claim.citations
            if fragments[citation.evidence_id].source_id == news_source_id
            and " ".join(citation.quote.split()) == " ".join(news.title.split())
        ),
        None,
    )
    event_text = headline_citation.quote if headline_citation else text("event_fact")
    event_evidence = evidence("event_fact")
    if headline_citation is not None:
        event_evidence = citation_evidence(headline_citation)

    mechanisms, mechanism_notes = client_analysis_block(
        "\n\n".join(h.mechanism for h in draft.hypotheses)
    )
    missing = tuple(
        dict.fromkeys(field for h in draft.hypotheses for field in h.missing_company_fields)
    )
    conditions = tuple(
        dict.fromkeys(condition for h in draft.hypotheses for condition in h.conditions)
    )
    warnings = tuple(dict.fromkeys(w.message for w in publication_checks(context, draft).warnings))
    raw_interpretation = text("interpretation")
    interpretation, interpretation_notes = (
        client_analysis_block(raw_interpretation) if raw_interpretation else (None, ())
    )
    fields = [
        CardField(id="impactKind", value="watch"),
        CardField(id="title", value=news.title),
        CardField(id="summary", value=mechanisms),
        CardField(
            id="sourceName", value=(urlsplit(news.url).hostname if news.url else None) or news.title
        ),
    ]
    if context.event.occurred_at is not None:
        fields.append(CardField(id="happenedAt", value=context.event.occurred_at.isoformat()))
    insight = Insight(
        id=str(snapshot.run_id),
        fields=tuple(fields),
        sections=(
            Section(id="whatHappened", body=event_text, evidence=event_evidence),
            Section(
                id="whyCompany",
                body=interpretation,
                evidence=evidence("company_fact"),
            ),
            Section(
                id="impact", body=mechanisms, evidence=evidence("interpretation", prefer_bank=True)
            ),
            Section(
                id="bankPosition", body=text("bank_position"), evidence=evidence("bank_position")
            ),
            Section(id="checkNext", body=hypothesis_checks(draft.hypotheses)),
            Section(
                id="limitations",
                body=client_limitations(
                    conditions, missing, warnings, notes=(*interpretation_notes, *mechanism_notes)
                ),
            ),
        ),
        followups=(),
    )
    return InsightExport(
        run_id=snapshot.run_id,
        company_id=company_id,
        audience_role=audience_role,
        insight=insight,
        sources=tuple(documents.values()),
        bindings=tuple(bindings),
    )
