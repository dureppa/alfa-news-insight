"""DB-aware batch checks without PostgreSQL or native OCR side effects."""

import hashlib
import io
import json
import shutil
import unittest
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psycopg
from alfa_pdf_ingestion import batch, pipeline
from alfa_pdf_ingestion.database import ImportResult, ProcessedResult
from alfa_pdf_ingestion.manifest import ManifestError
from test_pipeline import write_pdf


class DatabaseReuseBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.input = self.root / "input"
        self.input.mkdir()
        self.output = self.root / "new-batch"
        self.dsn = "unused-test-dsn"
        self.ocr = self.enterContext(
            patch(
                "alfa_pdf_ingestion.pipeline._run_ocr",
                side_effect=lambda source, destination: (
                    shutil.copyfile(source, destination),
                    "tesseract-test",
                )[1],
            )
        )
        self.enterContext(
            patch(
                "alfa_pdf_ingestion.pipeline._tesseract_version",
                return_value="tesseract-test",
            )
        )

    def saved_report(self, filename):
        return json.loads((self.output / filename).read_text(encoding="utf-8"))

    def test_new_output_reuses_database_without_ocr_and_keeps_each_input_filename(self):
        source = self.input / "first.pdf"
        write_pdf(source, ["First", None, "Third"])
        shutil.copyfile(source, self.input / "renamed.pdf")
        stored = ProcessedResult(8, 21, "a" * 64, 3)

        with patch("alfa_pdf_ingestion.batch.find_processed_result", return_value=stored) as lookup:
            prepared = batch.prepare_directory(self.input, self.output, dsn=self.dsn)

        self.assertEqual(prepared["schema_version"], 2)
        self.assertTrue(prepared["complete"])
        self.assertEqual(lookup.call_count, 2)
        self.assertFalse((self.output / "artifacts").exists())
        self.ocr.assert_not_called()
        names = ["first.pdf", "renamed.pdf"]
        for entry, expected_name in zip(prepared["entries"], names, strict=True):
            self.assertEqual(entry["status"], "stored")
            self.assertIsNone(entry["manifest"])
            self.assertEqual(entry["source"]["original_filename"], expected_name)
            self.assertEqual(
                entry["source"]["sha256"], hashlib.sha256(source.read_bytes()).hexdigest()
            )
            for field in ("title", "source_url", "published_at"):
                self.assertIsNone(entry["source"][field])
            self.assertEqual(
                entry["database_result"],
                {
                    "document_id": 8,
                    "processing_result_id": 21,
                    "result_sha256": "a" * 64,
                    "page_count": 3,
                },
            )
        self.assertEqual(len(prepared["entries"]), 2)
        prepare_bytes = (self.output / "batch-report.json").read_bytes()
        imported_sources = []

        def fake_reuse(dsn, source_metadata, profile, *, processing_result_id, result_sha256):
            self.assertEqual(dsn, self.dsn)
            self.assertEqual(profile, prepared["processing_profile"])
            self.assertEqual(processing_result_id, 21)
            self.assertEqual(result_sha256, "a" * 64)
            imported_sources.append(deepcopy(source_metadata))
            return ImportResult(8, len(imported_sources), 21, 3, False)

        with (
            patch("alfa_pdf_ingestion.batch.reuse_processed_result", side_effect=fake_reuse),
            patch("alfa_pdf_ingestion.batch.import_manifest") as ordinary_import,
        ):
            imported = batch.import_directory(self.dsn, self.output)

        ordinary_import.assert_not_called()
        self.assertTrue(imported["complete"])
        self.assertEqual(
            [entry["status"] for entry in imported["entries"]], ["existing", "existing"]
        )
        self.assertEqual([entry["processing_result_id"] for entry in imported["entries"]], [21, 21])
        self.assertEqual([metadata["original_filename"] for metadata in imported_sources], names)
        self.assertNotEqual(
            imported["entries"][0]["publication_id"], imported["entries"][1]["publication_id"]
        )
        self.assertEqual((self.output / "batch-report.json").read_bytes(), prepare_bytes)
        self.assertEqual(self.saved_report("import-report.json"), imported)
        self.assertFalse(list(self.output.rglob("*.pdf")))
        self.assertFalse(list(self.output.rglob("document.json")))
        self.ocr.assert_not_called()

    def test_mixed_database_hit_and_miss_and_changed_profile_require_only_needed_ocr(self):
        stored_source = self.input / "a-stored.pdf"
        write_pdf(stored_source, ["Known source"])
        write_pdf(self.input / "b-new.pdf", ["New source"])
        stored_sha = hashlib.sha256(stored_source.read_bytes()).hexdigest()
        initial_profile = pipeline.get_processing_profile()
        stored = ProcessedResult(8, 21, "a" * 64, 1)

        def lookup_result(dsn, source, profile):
            if source["sha256"] == stored_sha and profile == initial_profile:
                return stored
            return None

        with patch(
            "alfa_pdf_ingestion.batch.find_processed_result", side_effect=lookup_result
        ) as lookup:
            first = batch.prepare_directory(self.input, self.output, dsn=self.dsn)
            self.assertEqual(
                [entry["status"] for entry in first["entries"]], ["stored", "prepared"]
            )
            self.assertEqual(self.ocr.call_count, 1)
            with patch.object(pipeline, "PDF_PROCESSING_VERSION", "0.3.2"):
                changed = batch.prepare_directory(self.input, self.output, dsn=self.dsn)

        self.assertEqual(lookup.call_count, 4)
        self.assertEqual(
            [entry["status"] for entry in changed["entries"]], ["prepared", "prepared"]
        )
        self.assertEqual(self.ocr.call_count, 3)
        self.assertNotEqual(first["processing_profile"], changed["processing_profile"])
        self.assertNotEqual(first["entries"][1]["manifest"], changed["entries"][1]["manifest"])
        for entry in changed["entries"]:
            self.assertIsNone(entry.get("database_result"))
            self.assertTrue((self.output / entry["manifest"]).is_file())

    def test_database_error_stops_preparation_without_ocr_fallback_or_secret_leak(self):
        write_pdf(self.input / "a-first.pdf", ["First"])
        write_pdf(self.input / "b-second.pdf", ["Second"])
        secret = "db-lookup-password-never-print"
        dsn = f"postgresql://reader:{secret}@db/alfa"
        stdout, stderr = io.StringIO(), io.StringIO()

        with (
            patch(
                "alfa_pdf_ingestion.batch.find_processed_result",
                side_effect=psycopg.OperationalError(f"Failed using {dsn}"),
            ) as lookup,
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            report = batch.prepare_directory(self.input, self.output, dsn=dsn)

        self.assertFalse(report["complete"])
        self.assertEqual(lookup.call_count, 1)
        self.assertEqual(len(report["entries"]), 1)
        self.assertEqual(report["entries"][0]["status"], "failed")
        self.assertIsNone(report["entries"][0]["manifest"])
        self.assertTrue(report["entries"][0]["error"])
        saved = (self.output / "batch-report.json").read_text(encoding="utf-8")
        for output in (saved, stdout.getvalue(), stderr.getvalue()):
            self.assertNotIn(secret, output)
            self.assertNotIn(dsn, output)
        self.assertEqual(json.loads(saved), report)
        self.assertFalse((self.output / "artifacts").exists())
        self.ocr.assert_not_called()

    def test_invalid_stored_data_fails_one_entry_and_continues_without_ocr(self):
        write_pdf(self.input / "a-invalid.pdf", ["First"])
        write_pdf(self.input / "b-valid.pdf", ["Second"])
        with patch(
            "alfa_pdf_ingestion.batch.find_processed_result",
            side_effect=[
                ManifestError("Stored pages are incomplete"),
                ProcessedResult(8, 21, "a" * 64, 1),
            ],
        ) as lookup:
            report = batch.prepare_directory(self.input, self.output, dsn=self.dsn)

        self.assertTrue(report["complete"])
        self.assertEqual(lookup.call_count, 2)
        self.assertEqual([entry["status"] for entry in report["entries"]], ["failed", "stored"])
        self.assertTrue(report["entries"][0]["error"])
        self.assertIsNone(report["entries"][0]["manifest"])
        self.assertEqual(report["entries"][1]["source"]["original_filename"], "b-valid.pdf")
        self.assertFalse((self.output / "artifacts").exists())
        self.ocr.assert_not_called()

    def test_stale_database_reference_fails_import_without_ocr_or_bundle_fabrication(self):
        write_pdf(self.input / "source.pdf", ["Known source"])
        with patch(
            "alfa_pdf_ingestion.batch.find_processed_result",
            return_value=ProcessedResult(8, 21, "a" * 64, 1),
        ):
            batch.prepare_directory(self.input, self.output, dsn=self.dsn)
        prepare_bytes = (self.output / "batch-report.json").read_bytes()

        with (
            patch(
                "alfa_pdf_ingestion.batch.reuse_processed_result",
                side_effect=ManifestError("Stored result no longer exists"),
            ) as reuse,
            patch("alfa_pdf_ingestion.batch.import_manifest") as ordinary_import,
            patch("alfa_pdf_ingestion.batch.prepare_pdf") as prepare,
        ):
            imported = batch.import_directory(self.dsn, self.output)

        self.assertTrue(imported["complete"])
        self.assertEqual(reuse.call_count, 1)
        self.assertEqual(imported["entries"][0]["status"], "failed")
        self.assertTrue(imported["entries"][0]["error"])
        ordinary_import.assert_not_called()
        prepare.assert_not_called()
        self.ocr.assert_not_called()
        self.assertEqual((self.output / "batch-report.json").read_bytes(), prepare_bytes)
        self.assertEqual(self.saved_report("import-report.json"), imported)
        self.assertFalse((self.output / "artifacts").exists())
        self.assertFalse(list(self.output.rglob("*.pdf")))
        self.assertFalse(list(self.output.rglob("document.json")))


if __name__ == "__main__":
    unittest.main()
