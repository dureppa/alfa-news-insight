"""Resolve model-selected fragment IDs to exact, unchanged source spans."""

import re
from datetime import date
from itertools import pairwise
from typing import Annotated, Literal

from pydantic import Field, model_validator

from agent.contracts import AgentModel, NonBlank
from recommendations.models import (
    Channel,
    Coverage,
    ExtractedBatch,
    ExtractedEvent,
    GroundedTag,
    RateKind,
    Sector,
    SectorTag,
    Topic,
)

FragmentID = Annotated[int, Field(strict=True, ge=1)]
EventKind = Literal[
    "policy_rate",
    "loan_rate",
    "deposit_rate",
    "fx_move",
    "trade_measure",
    "industry_support",
    "industry_rule",
]
RATE_CHANNELS: dict[RateKind, tuple[Channel, ...]] = {
    "policy": ("financing", "liquidity"),
    "loan": ("financing",),
    "deposit": ("liquidity",),
}
RATE_PATTERNS: dict[RateKind, str] = {
    "policy": r"ключев\w*\s+ставк|ставк\w*\s+рефинансирован|policy\s+rate|base\s+rate",
    "loan": r"кредит|за[её]м|заимствован|лизинг|loan|lending",
    "deposit": r"депозит|вклад|deposit",
}
EVIDENCE_VERSION = "event-evidence-v2-fx"
_CURRENCY = re.compile(
    r"\b(?:рубл\w*|юан\w*|доллар\w*|евро|иен\w*|йен\w*|фунт\w*|франк\w*|"
    r"лир\w*|рупи\w*|тенге|дирхам\w*|манат\w*|злот\w*|валют\w*|"
    r"USD|EUR|CNY|RUB|JPY|GBP|CHF|TRY|INR|KZT|AED|USDRUB|CNYRUB|EURRUB)\b",
    re.IGNORECASE,
)
_OTHER_ASSET = re.compile(
    r"\b(?:brent|wti|нефт\w*|золот\w*|акци\w*|облигаци\w*|баррел\w*|"
    r"сырь\w*|товар\w*|биткоин\w*|bitcoin|btc)\b",
    re.IGNORECASE,
)
_FX_ACTION = re.compile(
    r"курс\w*|укреп\w*|ослаб\w*|подорож\w*|подешев\w*|сниз\w*|"
    r"вырос\w*|рост\w*|упал\w*|паден\w*|повыс\w*|торг\w*|котиров\w*|"
    r"exchange\s+rate|strengthen\w*|weaken\w*",
    re.IGNORECASE,
)


def has_currency_rate_evidence(event: ExtractedEvent) -> bool:
    """Conservative FX gate: a dollar-denominated asset price is not a currency move.

    Inspect the event subject and its own quote, not unrelated article paragraphs.
    Unknown currency names are left for review rather than treated as supported FX.
    Commodity names in a genuine currency quote can still explain the move.
    """
    if not _CURRENCY.search(event.subject.value) or _OTHER_ASSET.search(event.subject.value):
        return False
    quote = event.subject.quote
    if not _CURRENCY.search(quote):
        return False
    # A static rate such as "USD/RUB — 90" also provides exchange-rate evidence.
    currencies = {match.group().casefold() for match in _CURRENCY.finditer(quote)}
    return bool(_FX_ACTION.search(quote)) or (
        len(currencies) >= 2 and bool(re.search(r"\d", quote))
    )


KIND_TOPICS: dict[EventKind, Topic] = {
    "policy_rate": "interest_rate",
    "loan_rate": "interest_rate",
    "deposit_rate": "interest_rate",
    "fx_move": "fx",
    "trade_measure": "trade_restriction",
    "industry_support": "industry_regulation",
    "industry_rule": "industry_regulation",
}
KIND_CHANNELS: dict[EventKind, tuple[Channel, ...]] = {
    "policy_rate": RATE_CHANNELS["policy"],
    "loan_rate": RATE_CHANNELS["loan"],
    "deposit_rate": RATE_CHANNELS["deposit"],
    "fx_move": ("currency",),
    "trade_measure": ("trade",),
    "industry_support": ("strategy",),
    "industry_rule": ("compliance",),
}
KIND_RATES: dict[EventKind, RateKind] = {
    "policy_rate": "policy",
    "loan_rate": "loan",
    "deposit_rate": "deposit",
}


class EvidenceError(ValueError):
    """A stable diagnostic code, never source text or provider credentials."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class TextFragment(AgentModel):
    id: FragmentID
    start: int
    end: int
    text: NonBlank


def fragment_text(text: str, max_chars: int = 900) -> tuple[TextFragment, ...]:
    if max_chars < 100:
        raise ValueError("Fragment size must be at least 100 characters")
    result: list[TextFragment] = []
    for line in re.finditer(r"[^\n]+", text):
        # Sentence boundaries keep a forecast separate from an observed market move.
        boundaries = [
            0,
            *(
                match.end()
                for match in re.finditer(r"(?<=[.!?;])\s+(?=[А-ЯЁA-Z«\"])", line.group())
            ),
            len(line.group()),
        ]
        for left, right in pairwise(boundaries):
            start, end = line.start() + left, line.start() + right
            while start < end:
                while start < end and text[start].isspace():
                    start += 1
                if start == end:
                    break
                stop = min(end, start + max_chars)
                if stop < end:
                    spaces = list(re.finditer(r"\s+", text[start:stop]))
                    if spaces:
                        stop = start + spaces[-1].start()
                while stop > start and text[stop - 1].isspace():
                    stop -= 1
                result.append(
                    TextFragment(id=len(result) + 1, start=start, end=stop, text=text[start:stop])
                )
                start = stop
    return tuple(result)


class MentionReference(AgentModel):
    value: NonBlank
    fragment: FragmentID


class SectorReference(AgentModel):
    value: Sector
    fragment: FragmentID


class ReferencedEvent(AgentModel):
    topic: Topic
    kind: EventKind
    status: Literal["occurred", "announced", "forecast"]
    scope: Literal["business", "general", "retail"]
    coverage: Coverage
    subject: MentionReference
    facts: Annotated[tuple[FragmentID, ...], Field(min_length=1, max_length=4)]
    status_fragment: FragmentID
    coverage_fragment: FragmentID
    scope_fragment: FragmentID | None = None
    rate_fragment: FragmentID | None = None
    occurred_at: date | None = None
    date_fragment: FragmentID | None = None
    key_values: tuple[MentionReference, ...] = ()
    sectors: tuple[SectorReference, ...] = ()
    countries: tuple[MentionReference, ...] = ()


class ReferencedBatch(AgentModel):
    events: Annotated[tuple[ReferencedEvent, ...], Field(max_length=5)]
    empty_reason: Literal["out_of_scope", "no_supported_event"] | None = None

    @model_validator(mode="after")
    def explain_empty(self) -> "ReferencedBatch":
        if bool(self.events) == (self.empty_reason is not None):
            raise ValueError("Only an empty batch must have an empty_reason")
        return self


def resolve_references(
    batch: ReferencedBatch, fragments: tuple[TextFragment, ...]
) -> ExtractedBatch:
    indexed = {fragment.id: fragment.text for fragment in fragments}

    def quote(fragment_id: int) -> str:
        if fragment_id not in indexed:
            raise EvidenceError("unknown_fragment")
        return indexed[fragment_id]

    events: list[ExtractedEvent] = []
    for event in batch.events:
        if KIND_TOPICS[event.kind] != event.topic:
            raise EvidenceError("topic_kind_mismatch")
        rate_kind = KIND_RATES.get(event.kind)
        if rate_kind is not None and event.rate_fragment is None:
            raise EvidenceError("rate_evidence_missing")
        events.append(
            ExtractedEvent(
                topic=event.topic,
                channels=KIND_CHANNELS[event.kind],
                status=event.status,
                scope=event.scope,
                scope_quote=quote(event.scope_fragment)
                if event.scope_fragment is not None
                else None,
                coverage=event.coverage,
                coverage_quote=quote(event.coverage_fragment),
                rate_kind=rate_kind,
                rate_kind_quote=quote(event.rate_fragment)
                if event.rate_fragment is not None
                else None,
                subject=GroundedTag(value=event.subject.value, quote=quote(event.subject.fragment)),
                action=event.kind,
                status_quote=quote(event.status_fragment),
                occurred_at=event.occurred_at,
                date_quote=quote(event.date_fragment) if event.date_fragment is not None else None,
                key_values=tuple(
                    GroundedTag(value=tag.value, quote=quote(tag.fragment))
                    for tag in event.key_values
                ),
                sectors=tuple(
                    SectorTag(value=tag.value, quote=quote(tag.fragment)) for tag in event.sectors
                ),
                countries=tuple(
                    GroundedTag(value=tag.value, quote=quote(tag.fragment))
                    for tag in event.countries
                ),
                facts=tuple(dict.fromkeys(quote(fragment_id) for fragment_id in event.facts)),
            )
        )
    return ExtractedBatch(events=tuple(events))
