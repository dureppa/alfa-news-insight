"""Lossless layout, explicit uncertainty, immutable legacy inputs; no OCR or network."""

import copy
import hashlib
import json
import shutil
import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from alfa_pdf_ingestion.layout import (
    Word,
    assemble_page,
    layout_sha256,
    prepare_layout,
    read_layout,
    validate_layout,
)
from alfa_pdf_ingestion.manifest import ManifestError, load_manifest
from alfa_pdf_ingestion.models import PageText
from alfa_pdf_ingestion.quality import check_quality
from manifest_fixtures import make_bundle, write_manifest
from pypdf import PdfReader
from test_pipeline import write_pdf


def layout_bundle(root: Path, schema: int = 2) -> tuple[Path, dict]:
    path, data = make_bundle(root, schema=schema)
    write_pdf(root / "source.pdf", ["Revenue 1119 2026", None])
    shutil.copyfile(root / "source.pdf", root / "searchable.pdf")
    data["source"]["sha256"] = hashlib.sha256((root / "source.pdf").read_bytes()).hexdigest()
    data["pages"] = [
        {"page_number": i, "text": p.extract_text() or ""}
        for i, p in enumerate(PdfReader(root / "source.pdf").pages, 1)
    ]
    if schema == 2:
        data["quality"] = asdict(
            check_quality([PageText(p["page_number"], p["text"]) for p in data["pages"]])
        )
    write_manifest(path, data)
    return path, data


class LayoutTests(unittest.TestCase):
    def test_two_columns_keep_short_heading_and_left_to_right_continuation(self) -> None:
        words = [Word("title", "Title", (30, 30, 520, 50))]
        for i in range(12):
            words.extend(
                [
                    Word(f"l{i}", f"Left{chr(97 + i)}", (30, 160 + i * 12, 140, 168 + i * 12)),
                    Word(f"r{i}", f"Right{chr(97 + i)}", (330, 160 + i * 12, 440, 168 + i * 12)),
                ]
            )
        words.append(Word("footer", "2026", (30, 780, 80, 788)))
        raw = " ".join(w.text for w in words)
        page = assemble_page(1, 600, 800, raw, tuple(words))
        self.assertIsNotNone(page.gutter)
        by_id = {b.id: b for b in page.blocks}
        text = " ".join(by_id[i].text for i in page.reading_order)
        self.assertTrue(text.startswith("Title"))
        self.assertTrue(text.endswith("2026"))
        self.assertLess(text.index("Leftl"), text.index("Righta"))
        self.assertEqual(
            sorted(i for b in page.blocks for i in b.word_ids), sorted(w.id for w in words)
        )
        self.assertEqual(page.raw_text, raw)

    def test_table_and_unknown_symbols_are_retained_and_not_approved(self) -> None:
        words = []
        for row in range(6):
            for col, text in enumerate(["MMK", "2020", "2021", "1119", "67%"]):
                words.append(
                    Word(
                        f"w{row}-{col}",
                        text,
                        (30 + col * 100, 150 + row * 14, 90 + col * 100, 158 + row * 14),
                    )
                )
        words.append(Word("symbol", "@", (30, 260, 40, 268)))
        page = assemble_page(1, 600, 800, " ".join(w.text for w in words), tuple(words))
        self.assertIsNone(page.gutter)
        self.assertIn("table_or_chart_requires_review", page.review_flags)
        self.assertEqual(sum(len(b.word_ids) for b in page.blocks), len(words))
        self.assertTrue(any(b.kind == "unknown" and b.text == "@" for b in page.blocks))

    def test_old_schemas_and_blank_pages_survive_without_repeating_ocr(self) -> None:
        for schema in (1, 2):
            with self.subTest(schema=schema), TemporaryDirectory() as tmp:
                root = Path(tmp)
                path, data = layout_bundle(root, schema)
                before = {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}
                output = root / "layout"
                with (
                    patch(
                        "alfa_pdf_ingestion.pipeline._run_ocr", side_effect=AssertionError("No OCR")
                    ),
                    patch("subprocess.run", side_effect=AssertionError("No processes")),
                ):
                    layer = prepare_layout(root, output)
                self.assertEqual(
                    {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}, before
                )
                self.assertEqual(
                    [p["raw_text"] for p in layer["pages"]], [p["text"] for p in data["pages"]]
                )
                self.assertEqual(layer["pages"][1]["words"], [])
                self.assertEqual(layer["pages"][1]["reading_order"], [])
                self.assertEqual(
                    read_layout(
                        output / "layout.json", load_manifest(path), root / "searchable.pdf"
                    ),
                    layer,
                )
                with self.assertRaises(ManifestError):
                    prepare_layout(root, output)
                newer = copy.deepcopy(layer)
                newer["created_at"] = "2027-01-01T00:00:00+00:00"
                self.assertEqual(layout_sha256(layer), layout_sha256(newer))

    def test_rejects_changed_raw_text_missing_words_and_forged_geometry(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path, _ = layout_bundle(root)
            parent = load_manifest(path)
            layer = prepare_layout(root, root / "layout")

            def raw(d: dict) -> None:
                d["pages"][0]["raw_text"] = "rewritten"

            def word(d: dict) -> None:
                d["pages"][0]["blocks"][0]["word_ids"].pop()

            def box(d: dict) -> None:
                d["pages"][0]["blocks"][0]["bbox"][0] += 1

            def order(d: dict) -> None:
                d["pages"][0]["reading_order"] = []

            for mutate in (raw, word, box, order):
                with self.subTest(mutation=mutate.__name__):
                    changed = copy.deepcopy(layer)
                    mutate(changed)
                    with self.assertRaises(ManifestError):
                        validate_layout(changed, parent)
            tampered = copy.deepcopy(layer)
            tampered["searchable_sha256"] = "0" * 64
            (root / "tampered.json").write_text(json.dumps(tampered))
            with self.assertRaises(ManifestError):
                read_layout(root / "tampered.json", parent, root / "searchable.pdf")
            write_pdf(root / "searchable.pdf", ["Different", None])
            with self.assertRaisesRegex(ManifestError, "не соответствует"):
                prepare_layout(root, root / "other")

    def test_coordinate_loss_is_explicit(self) -> None:
        page = assemble_page(1, 600, 800, "Revenue 1119", ())
        self.assertIn("coordinates_missing_requires_review", page.review_flags)
        self.assertIn("numeric_characters_differ_requires_review", page.review_flags)
