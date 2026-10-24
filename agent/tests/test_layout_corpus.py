"""Layout-backed quote boundaries, explicit curation and legacy wire compatibility."""

import json
import re

import pytest

from agent.bank_rag.layouts import (
    StoredBlock,
    StoredLayout,
    StoredPage,
    StoredWord,
    canonical_layout_hash,
    select_layout_text,
    validate_stored_layout,
)
from agent.bank_rag.models import BankDocument, ChunkSettings, CorpusManifest, Selection, TextRegion
from agent.contracts import AgentContext, SourceFragment
from agent.product_codes import agent_context_payload


def synthetic_layout(raw: str, source_hash: str, parent_hash: str) -> StoredLayout:
    words: list[StoredWord] = []
    blocks: list[StoredBlock] = []
    for n, sentence in enumerate(re.findall(r".+?(?:\.\s+|$)", raw)):
        group = []
        for i, token in enumerate(sentence.split()):
            word = StoredWord(
                id=f"w{len(words)}",
                text=token,
                bbox=(10 + i * 12, 20 + n * 12, 20 + i * 12, 28 + n * 12),
            )
            words.append(word)
            group.append(word)
        if group:
            blocks.append(
                StoredBlock(
                    id=f"b{n}",
                    word_ids=[w.id for w in group],
                    text=" ".join(w.text for w in group),
                    bbox=(group[0].bbox[0], 20 + n * 12, group[-1].bbox[2], 28 + n * 12),
                    column=0,
                    kind="text",
                )
            )
    blocks[-1] = blocks[-1].model_copy(update={"kind": "numeric_region"})
    return StoredLayout(
        schema_version=1,
        source_sha256=source_hash,
        parent_result_sha256=parent_hash,
        searchable_sha256="b" * 64,
        profile={"layout_version": "pdf-layout-1"},
        created_at="2026-10-24T00:00:00+00:00",
        review_status="unreviewed",
        pages=[
            StoredPage(
                page_number=1,
                width=600,
                height=1000,
                raw_text=raw,
                words=words,
                blocks=blocks,
                reading_order=[b.id for b in blocks],
                gutter=300,
                review_flags=["table_or_chart_requires_review"],
            )
        ],
    )


def prepared() -> StoredLayout:
    return synthetic_layout(
        "Ключевая ставка влияет на стоимость финансирования, но условия договора неизвестны. Прогноз инфляции остаётся неопределённым, данные требуют проверки. Показатели таблицы не проверены.",
        "a" * 64,
        "c" * 64,
    )


def checked(layout: StoredLayout) -> StoredLayout:
    data = layout.model_dump(mode="json")
    return validate_stored_layout(
        data, canonical_layout_hash(data), "a" * 64, "c" * 64, [(1, layout.pages[0].raw_text)]
    )


def test_rejects_silent_layout_switch_and_empty_curated_selection() -> None:
    with pytest.raises(ValueError):
        CorpusManifest(
            selections=(Selection(processing_result_id=1, publication_id=1),),
            chunking=ChunkSettings(version="layout-blocks-v1"),
        )
    assert (
        CorpusManifest(
            selections=(Selection(processing_result_id=1, publication_id=1),)
        ).chunking.version
        == "page-sentences-v1"
    )


def test_exact_block_text_coordinates_and_gate() -> None:
    layout = checked(prepared())
    digest = canonical_layout_hash(layout.model_dump(mode="json"))
    selected = TextRegion(page=1, block_ids=("b0", "b1"), review_note="Visual text check")
    source = BankDocument(source_id="bankpdf:test", title="Test PDF")
    settings = ChunkSettings(version="layout-blocks-v1")
    fragment = select_layout_text(layout, digest, source, (selected,), settings, ("unreviewed",))[
        0
    ].fragment
    assert fragment.text == " ".join(b.text for b in layout.pages[0].blocks[:2])
    assert fragment.origin is not None and fragment.origin.block_ids == ("b0", "b1")
    assert fragment.origin.end - fragment.origin.start == len(fragment.text)
    assert SourceFragment.model_validate_json(fragment.model_dump_json()) == fragment
    for region in [
        TextRegion(page=1, block_ids=("b2",), review_note="table"),
        TextRegion(page=1, block_ids=("b1", "b0"), review_note="wrong order"),
        TextRegion(page=1, block_ids=("missing",), review_note="missing"),
    ]:
        with pytest.raises(ValueError):
            select_layout_text(layout, digest, source, (region,), settings, ())
    changed = layout.model_copy(
        update={"pages": [layout.pages[0].model_copy(update={"words": layout.pages[0].words[:-1]})]}
    )
    with pytest.raises(ValueError):
        checked(changed)
    with pytest.raises(ValueError):
        validate_stored_layout(
            layout.model_dump(mode="json"),
            "0" * 64,
            "a" * 64,
            "c" * 64,
            [(1, layout.pages[0].raw_text)],
        )


def test_origin_is_persisted_but_not_sent_as_model_evidence(context: AgentContext) -> None:
    layout = checked(prepared())
    fragment = select_layout_text(
        layout,
        canonical_layout_hash(layout.model_dump(mode="json")),
        BankDocument(source_id="bankpdf:test", title="Test"),
        (TextRegion(page=1, block_ids=("b0", "b1"), review_note="visual check"),),
        ChunkSettings(version="layout-blocks-v1"),
        (),
    )[0].fragment
    updated = context.model_copy(update={"bank_materials": (fragment,)})
    assert "origin" in updated.model_dump(mode="json")["bank_materials"][0]
    wire = agent_context_payload(updated)
    assert '"origin"' not in json.dumps(wire)
    assert AgentContext.model_validate(wire["context"]).bank_materials[0].text == fragment.text
    assert "origin" not in context.company.facts[0].model_dump(mode="json")
