"""Batch behavior without native OCR, PostgreSQL, or container side effects."""

import fcntl
import json
import shutil
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psycopg
from alfa_pdf_ingestion import batch, pipeline
from alfa_pdf_ingestion.database import ImportResult
from alfa_pdf_ingestion.manifest import load_manifest
from test_pipeline import write_pdf


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.input = self.root / "input"
        self.input.mkdir()
        self.output = self.root / "batch"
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

    def manifest_path(self, entry):
        return self.output / entry["manifest"]

    def saved_prepare_report(self):
        return json.loads((self.output / "batch-report.json").read_text())

    def test_reuses_ocr_for_repeated_and_renamed_identical_inputs(self):
        source = self.input / "first.pdf"
        write_pdf(source, ["Report 125.4%"])

        first = batch.prepare_directory(self.input, self.output)
        shutil.copyfile(source, self.input / "renamed.pdf")
        second = batch.prepare_directory(self.input, self.output)

        self.assertEqual(self.ocr.call_count, 1)
        self.assertTrue(first["complete"])
        self.assertEqual(first["entries"][0]["status"], "prepared")
        self.assertEqual(len(second["entries"]), 2)
        self.assertEqual({entry["status"] for entry in second["entries"]}, {"reused"})
        self.assertEqual(len({entry["manifest"] for entry in second["entries"]}), 1)
        for entry in second["entries"]:
            self.assertEqual(entry["source"]["original_filename"], Path(entry["input_file"]).name)
            self.assertIsNone(entry["source"]["title"])
            self.assertIsNone(entry["source"]["source_url"])
            self.assertIsNone(entry["source"]["published_at"])
        self.assertEqual(self.saved_prepare_report(), second)

    def test_changed_settings_and_processing_version_do_not_reuse_old_artifacts(self):
        write_pdf(self.input / "source.pdf", ["Report"])
        first = batch.prepare_directory(self.input, self.output)
        first_manifest = self.manifest_path(first["entries"][0])
        first_bytes = first_manifest.read_bytes()

        with patch.dict(pipeline.OCR_SETTINGS, {"oversample": 400}):
            changed_settings = batch.prepare_directory(self.input, self.output)
        with patch.object(pipeline, "PDF_PROCESSING_VERSION", "0.3.2"):
            changed_version = batch.prepare_directory(self.input, self.output)

        self.assertEqual(self.ocr.call_count, 3)
        reports = (first, changed_settings, changed_version)
        self.assertEqual(len({report["entries"][0]["manifest"] for report in reports}), 3)
        self.assertNotEqual(first["processing_profile"], changed_settings["processing_profile"])
        self.assertNotEqual(first["processing_profile"], changed_version["processing_profile"])
        self.assertEqual(first_manifest.read_bytes(), first_bytes)
        for report in reports:
            self.assertEqual(report["entries"][0]["status"], "prepared")
            self.assertTrue(self.manifest_path(report["entries"][0]).is_file())

    def test_rejects_corrupt_cache_and_keeps_it_while_creating_a_new_attempt(self):
        write_pdf(self.input / "source.pdf", ["Report"])
        first = batch.prepare_directory(self.input, self.output)
        rejected_manifest = self.manifest_path(first["entries"][0])
        rejected_manifest.write_text("{interrupted manifest", encoding="utf-8")
        marker = rejected_manifest.parent / "keep.txt"
        marker.write_text("do not remove", encoding="utf-8")

        second = batch.prepare_directory(self.input, self.output)

        self.assertEqual(self.ocr.call_count, 2)
        self.assertEqual(second["entries"][0]["status"], "prepared")
        self.assertGreaterEqual(second["cache_rejected"], 1)
        self.assertNotEqual(self.manifest_path(second["entries"][0]), rejected_manifest)
        self.assertEqual(rejected_manifest.read_text(), "{interrupted manifest")
        self.assertEqual(marker.read_text(), "do not remove")
        self.assertTrue((rejected_manifest.parent / "source.pdf").is_file())

    def test_changed_valid_json_and_damaged_searchable_pdf_are_not_reused(self):
        for filename in ("document.json", "searchable.pdf"):
            with self.subTest(filename=filename):
                source_root = self.root / f"input-{filename}"
                source_root.mkdir()
                write_pdf(source_root / "source.pdf", ["Original report"])
                output_root = self.root / f"batch-{filename}"
                previous_ocr_calls = self.ocr.call_count
                first = batch.prepare_directory(source_root, output_root)
                old_manifest = output_root / first["entries"][0]["manifest"]
                old_receipt = old_manifest.parent / "bundle-receipt.json"
                receipt_before = old_receipt.read_bytes()
                damaged = old_manifest.parent / filename
                if filename == "document.json":
                    data = json.loads(damaged.read_text())
                    data["pages"][0]["text"] = "Changed report 999.9"
                    damaged.write_text(json.dumps(data), encoding="utf-8")
                else:
                    damaged.write_bytes(b"%PDF-1.7\nnot a valid searchable PDF")
                damaged_bytes = damaged.read_bytes()
                # Schema/source verification alone does not detect either case.
                load_manifest(old_manifest)

                second = batch.prepare_directory(source_root, output_root)

                self.assertEqual(self.ocr.call_count, previous_ocr_calls + 2)
                self.assertEqual(second["entries"][0]["status"], "prepared")
                self.assertGreaterEqual(second["cache_rejected"], 1)
                self.assertNotEqual(
                    second["entries"][0]["manifest"], first["entries"][0]["manifest"]
                )
                self.assertEqual(damaged.read_bytes(), damaged_bytes)
                self.assertEqual(old_receipt.read_bytes(), receipt_before)
                self.assertTrue((old_manifest.parent / "source.pdf").is_file())

    def test_occupied_batch_lock_rejects_prepare_and_import_before_work(self):
        write_pdf(self.input / "source.pdf", ["Report"])
        self.output.mkdir()

        with (self.output / ".batch.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with (
                patch("alfa_pdf_ingestion.batch.get_processing_profile") as profile,
                patch("alfa_pdf_ingestion.batch.import_manifest") as importer,
            ):
                with self.assertRaises(batch.BatchError):
                    batch.prepare_directory(self.input, self.output)
                with self.assertRaises(batch.BatchError):
                    batch.import_directory("unused-test-dsn", self.output)
                profile.assert_not_called()
                importer.assert_not_called()

        self.ocr.assert_not_called()
        self.assertFalse((self.output / "batch-report.json").exists())
        self.assertFalse((self.output / "import-report.json").exists())

    def test_one_invalid_pdf_does_not_prevent_other_files_from_being_prepared(self):
        (self.input / "a-broken.pdf").write_bytes(b"%PDF-1.7\nnot a valid PDF")
        write_pdf(self.input / "b-first.pdf", ["First"])
        write_pdf(self.input / "c-second.pdf", ["Second"])

        report = batch.prepare_directory(self.input, self.output)
        entries = {Path(entry["input_file"]).name: entry for entry in report["entries"]}

        self.assertTrue(report["complete"])
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries["a-broken.pdf"]["status"], "failed")
        self.assertIsNone(entries["a-broken.pdf"]["manifest"])
        self.assertTrue(entries["a-broken.pdf"]["error"])
        for name in ("b-first.pdf", "c-second.pdf"):
            self.assertEqual(entries[name]["status"], "prepared")
            self.assertTrue(self.manifest_path(entries[name]).is_file())
        self.assertEqual(self.ocr.call_count, 2)
        self.assertEqual(self.saved_prepare_report(), report)
        with patch(
            "alfa_pdf_ingestion.batch.import_manifest",
            return_value=ImportResult(1, 1, 1, 1, True),
        ) as importer:
            imported = batch.import_directory("unused-test-dsn", self.output)
        self.assertEqual(importer.call_count, 2)
        self.assertEqual(imported["entries"][0]["status"], "not_prepared")
        self.assertEqual(
            [entry["status"] for entry in imported["entries"][1:]], ["imported", "imported"]
        )

    def test_import_retry_reuses_results_and_rebinds_each_source_filename(self):
        source = self.input / "first.pdf"
        write_pdf(source, ["Report"])
        shutil.copyfile(source, self.input / "renamed.pdf")
        prepared = batch.prepare_directory(self.input, self.output)
        manifests_before = {
            entry["manifest"]: self.manifest_path(entry).read_bytes()
            for entry in prepared["entries"]
        }
        imported_sources = []
        known_results = {}
        known_publications = {}

        def fake_import(dsn, manifest):
            imported_sources.append(deepcopy(manifest.data["source"]))
            result_key = manifest.result_sha256
            created = result_key not in known_results
            result_id = known_results.setdefault(result_key, len(known_results) + 1)
            publication_id = known_publications.setdefault(
                manifest.source_metadata_sha256, len(known_publications) + 1
            )
            return ImportResult(1, publication_id, result_id, len(manifest.data["pages"]), created)

        with patch("alfa_pdf_ingestion.batch.import_manifest", side_effect=fake_import):
            first = batch.import_directory("unused-test-dsn", self.output)
            second = batch.import_directory("unused-test-dsn", self.output)

        self.assertTrue(first["complete"])
        self.assertEqual([entry["status"] for entry in first["entries"]], ["imported", "existing"])
        self.assertEqual([entry["status"] for entry in second["entries"]], ["existing", "existing"])
        self.assertEqual(len(known_results), 1)
        self.assertEqual(len(known_publications), 2)
        self.assertEqual(
            [source["original_filename"] for source in imported_sources],
            ["first.pdf", "renamed.pdf", "first.pdf", "renamed.pdf"],
        )
        for relative, original in manifests_before.items():
            self.assertEqual((self.output / relative).read_bytes(), original)
        self.assertEqual(self.ocr.call_count, 1)
        saved = json.loads((self.output / "import-report.json").read_text())
        self.assertEqual(saved, second)

    def test_interrupted_batch_and_database_failure_keep_bundles_for_a_retry(self):
        write_pdf(self.input / "first.pdf", ["First"])
        write_pdf(self.input / "second.pdf", ["Second"])
        prepared = batch.prepare_directory(self.input, self.output)
        bundles_before = {
            path: path.read_bytes()
            for entry in prepared["entries"]
            for path in self.manifest_path(entry).parent.iterdir()
            if path.is_file()
        }
        secret = "batch-test-password-never-print"
        dsn = f"postgresql://user:{secret}@db/alfa"

        report_path = self.output / "batch-report.json"
        finished_report = report_path.read_text()
        interrupted_report = deepcopy(prepared)
        interrupted_report["complete"] = False
        report_path.write_text(json.dumps(interrupted_report), encoding="utf-8")
        with (
            patch("alfa_pdf_ingestion.batch.import_manifest") as importer,
            self.assertRaises(batch.BatchError),
        ):
            batch.import_directory(dsn, self.output)
        importer.assert_not_called()
        report_path.write_text(finished_report, encoding="utf-8")

        with patch(
            "alfa_pdf_ingestion.batch.import_manifest",
            side_effect=psycopg.OperationalError(f"could not connect using {dsn}"),
        ) as importer:
            report = batch.import_directory(dsn, self.output)

        self.assertFalse(report["complete"])
        self.assertEqual(importer.call_count, 1)
        self.assertEqual(report["entries"][0]["status"], "failed")
        serialized = (self.output / "import-report.json").read_text()
        self.assertNotIn(secret, serialized)
        self.assertNotIn(dsn, serialized)
        self.assertEqual(json.loads(serialized), report)
        for path, original in bundles_before.items():
            self.assertEqual(path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
