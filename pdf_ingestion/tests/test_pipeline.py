"""Behavior checks; native OCR is exercised separately on real documents."""

import hashlib
import io
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from alfa_pdf_ingestion.cli import main
from alfa_pdf_ingestion.pipeline import PreparationError, _publish, _run_ocr, prepare_pdf
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


def write_pdf(path: Path, texts: list[str | None], *, password: str | None = None):
    """Generate tiny PDFs without redistributing bank research in Git."""
    writer = PdfWriter()
    for text in texts:
        page = writer.add_blank_page(width=595, height=842)
        if text is None:
            continue
        font = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
        page[NameObject("/Resources")] = DictionaryObject(
            {
                NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
            }
        )
        content = DecodedStreamObject()
        content.set_data(f"BT /F1 12 Tf 40 780 Td ({text}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(content)
    if password:
        writer.encrypt(password)
    with path.open("wb") as stream:
        writer.write(stream)


class PreparationTests(unittest.TestCase):
    def test_zero_pages_in_ocr_backend_is_rejected_before_workers_start(self):
        with patch("pikepdf.Pdf.open") as opened, patch("ocrmypdf.ocr") as ocr:
            opened.return_value.__enter__.return_value.pages = []
            with self.assertRaisesRegex(PreparationError, "не обнаружил страниц"):
                _run_ocr(Path("source.pdf"), Path("searchable.pdf"))
        ocr.assert_not_called()

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "input.pdf"
        self.output = self.root / "prepared"

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_preserves_every_page_and_source_provenance(self, run_ocr):
        write_pdf(self.source, ["Native text", None, None])
        original_bytes = self.source.read_bytes()

        def fake_ocr(source, destination):
            write_pdf(destination, ["Native text", "OCR 4,6/% -1082 +3x", None])
            return "tesseract-test"

        run_ocr.side_effect = fake_ocr
        document = prepare_pdf(self.source, self.output)
        saved = json.loads((self.output / "document.json").read_text())

        self.assertEqual([p.page_number for p in document.pages], [1, 2, 3])
        self.assertEqual(document.pages[0].text, "Native text")
        self.assertIn("4,6/% -1082 +3x", document.pages[1].text)
        self.assertEqual(document.pages[2].text, "")
        self.assertEqual(saved["pages"][2], {"page_number": 3, "text": ""})
        self.assertEqual(saved["source"]["sha256"], hashlib.sha256(original_bytes).hexdigest())
        self.assertEqual(saved["source"]["original_filename"], "input.pdf")
        self.assertIsNone(saved["source"]["published_at"])
        self.assertIsNone(saved["source"]["source_url"])
        self.assertEqual(saved["review_status"], "unreviewed")
        self.assertEqual(saved["processing"]["languages"], ["rus", "eng"])
        self.assertEqual(saved["processing"]["ocr_settings"]["skip_text"], True)
        self.assertEqual((self.output / "source.pdf").read_bytes(), original_bytes)
        self.assertEqual(self.source.read_bytes(), original_bytes)

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_saves_explicit_publication_metadata(self, run_ocr):
        write_pdf(self.source, ["Example"])
        run_ocr.side_effect = lambda src, dst: (shutil.copyfile(src, dst), "test")[1]
        document = prepare_pdf(
            self.source,
            self.output,
            title="Bank research",
            source_url="https://example.org/report.pdf",
            published_at=date(2026, 9, 11),
        )
        self.assertEqual(document.source.published_at, "2026-09-11")
        self.assertEqual(document.source.title, "Bank research")
        self.assertEqual(document.source.source_url, "https://example.org/report.pdf")

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_serializes_quality_warnings_without_changing_page_text(self, run_ocr):
        texts = ["Premium 806n", "2024 2025 112026", "Revenue 150 py6"]
        write_pdf(self.source, texts)
        run_ocr.side_effect = lambda src, dst: (shutil.copyfile(src, dst), "test")[1]

        document = prepare_pdf(self.source, self.output)
        saved = json.loads((self.output / "document.json").read_text())

        self.assertEqual(saved["schema_version"], 2)
        self.assertEqual(saved["processing"]["pipeline_version"], "0.3.1")
        self.assertEqual([page["text"] for page in saved["pages"]], texts)
        self.assertEqual(saved["quality"]["ruleset_version"], "0.1.0")
        self.assertEqual(len(saved["quality"]["issues"]), 3)
        self.assertEqual(len(document.quality.issues), 3)
        self.assertEqual(saved["review_status"], "unreviewed")
        for issue in saved["quality"]["issues"]:
            text = saved["pages"][issue["page_number"] - 1]["text"]
            self.assertEqual(text[issue["start"] : issue["end"]], issue["text"])

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_no_warnings_does_not_approve_document(self, run_ocr):
        write_pdf(self.source, ["Revenue 125.4% in 1H2026"])
        run_ocr.side_effect = lambda src, dst: (shutil.copyfile(src, dst), "test")[1]

        document = prepare_pdf(self.source, self.output)

        self.assertEqual(document.quality.issues, [])
        self.assertEqual(document.review_status, "unreviewed")

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_cli_reports_warnings_but_preparation_still_succeeds(self, run_ocr):
        write_pdf(self.source, ["Premium 806n"])
        run_ocr.side_effect = lambda src, dst: (shutil.copyfile(src, dst), "test")[1]
        stdout = io.StringIO()

        with redirect_stdout(stdout):
            result = main([str(self.source), "--output-dir", str(self.output)])

        self.assertEqual(result, 0)
        self.assertIn("Предупреждений проверки: 1", stdout.getvalue())
        self.assertIn("review_status=unreviewed", stdout.getvalue())

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_refuses_existing_output_without_touching_it(self, run_ocr):
        write_pdf(self.source, ["Example"])
        self.output.mkdir()
        marker = self.output / "keep.txt"
        marker.write_text("keep")
        with self.assertRaisesRegex(PreparationError, "уже существует"):
            prepare_pdf(self.source, self.output)
        run_ocr.assert_not_called()
        self.assertEqual(marker.read_text(), "keep")

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_ocr_failure_leaves_no_published_or_temporary_result(self, run_ocr):
        write_pdf(self.source, [None])
        original_bytes = self.source.read_bytes()
        run_ocr.side_effect = PreparationError("OCR failed")
        with self.assertRaisesRegex(PreparationError, "OCR failed"):
            prepare_pdf(self.source, self.output)
        self.assertFalse(self.output.exists())
        self.assertEqual(list(self.root.glob(".prepared-*")), [])
        self.assertEqual(self.source.read_bytes(), original_bytes)

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_rejects_changed_page_count(self, run_ocr):
        write_pdf(self.source, ["First", None])

        def fake_ocr(src, dst):
            write_pdf(dst, ["First"])
            return "test"

        run_ocr.side_effect = fake_ocr
        with self.assertRaisesRegex(PreparationError, "число страниц"):
            prepare_pdf(self.source, self.output)
        self.assertFalse(self.output.exists())

    @patch("alfa_pdf_ingestion.pipeline._run_ocr")
    def test_rejects_corrupt_and_encrypted_input_before_ocr(self, run_ocr):
        self.source.write_bytes(b"%PDF-1.7\nnot a valid PDF")
        with self.assertRaises(PreparationError):
            prepare_pdf(self.source, self.output)
        write_pdf(self.source, ["Private"], password="secret")
        with self.assertRaisesRegex(PreparationError, "Зашифрованные"):
            prepare_pdf(self.source, self.output)
        run_ocr.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_missing_source_returns_a_readable_cli_error(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            result = main([str(self.source), "--output-dir", str(self.output)])
        self.assertEqual(result, 1)
        self.assertIn("Исходный файл не найден", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())
        self.assertFalse(self.output.exists())

    def test_losing_publisher_does_not_delete_an_existing_directory(self):
        self.output.mkdir()
        marker = self.output / "keep.txt"
        marker.write_text("another run")
        with self.assertRaises(FileExistsError):
            _publish(self.root / "unused-staging", self.output)
        self.assertEqual(marker.read_text(), "another run")

    def test_interrupted_publication_cleans_up_its_own_directory(self):
        staging = self.root / "staging"
        staging.mkdir()
        for name in ("source.pdf", "searchable.pdf", "document.json"):
            (staging / name).write_bytes(b"fixture")
        real_replace = Path.replace

        def interrupted(path, destination):
            if path.name == "searchable.pdf":
                raise KeyboardInterrupt
            return real_replace(path, destination)

        with patch.object(Path, "replace", interrupted), self.assertRaises(KeyboardInterrupt):
            _publish(staging, self.output)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
