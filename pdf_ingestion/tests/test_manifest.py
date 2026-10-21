import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from alfa_pdf_ingestion.manifest import ManifestError, load_manifest
from manifest_fixtures import make_bundle, write_manifest


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path, self.data = make_bundle(Path(self.temp.name))

    def load(self):
        write_manifest(self.path, self.data)
        return load_manifest(self.path)

    def test_preserves_raw_unicode_crlf_blank_pages_and_warning_positions(self):
        before = self.path.read_bytes()
        loaded = load_manifest(self.path)
        self.assertEqual(loaded.data, self.data)
        self.assertEqual(loaded.data["pages"][1]["text"], "")
        self.assertIn("\r\n", loaded.data["pages"][0]["text"])
        self.assertEqual(len(loaded.data["quality"]["issues"]), 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_schema_one_does_not_gain_a_quality_report(self):
        self.data["schema_version"] = 1
        del self.data["quality"]
        self.assertNotIn("quality", self.load().data)

    def test_modified_or_missing_original_is_rejected(self):
        source = self.path.parent / "source.pdf"
        source.write_bytes(b"modified")
        with self.assertRaisesRegex(ManifestError, "SHA256"):
            load_manifest(self.path)
        source.unlink()
        with self.assertRaises(ManifestError):
            load_manifest(self.path)

    def test_unknown_fields_and_versions_are_not_silently_discarded(self):
        for extra in ({"schema_version": 3}, {"unexpected": "data"}):
            with self.subTest(extra=extra):
                original = copy.deepcopy(self.data)
                self.data.update(extra)
                with self.assertRaises(ManifestError):
                    self.load()
                self.data = original

    def test_missing_duplicate_and_out_of_order_pages_are_rejected(self):
        for number in (0, 1, 3, True):
            with self.subTest(number=number):
                self.data["pages"][1]["page_number"] = number
                with self.assertRaises(ManifestError):
                    self.load()

    def test_warning_must_match_the_exact_original_span(self):
        self.data["quality"]["issues"][0]["start"] += 1
        with self.assertRaisesRegex(ManifestError, "Позиция"):
            self.load()

    def test_review_status_is_never_implicitly_approved(self):
        self.data["review_status"] = "verified"
        with self.assertRaisesRegex(ManifestError, "unreviewed"):
            self.load()

    def test_invalid_dates_and_naive_timestamps_are_rejected(self):
        self.data["source"]["published_at"] = "2026-02-30"
        with self.assertRaises(ManifestError):
            self.load()
        self.data["source"]["published_at"] = None
        self.data["processing"]["processed_at"] = "2026-10-21T01:00:00"
        with self.assertRaises(ManifestError):
            self.load()

    def test_null_byte_and_unpaired_surrogate_are_rejected_without_repair(self):
        for text in ("raw\x00text", "raw\ud800text"):
            with self.subTest(text=repr(text)):
                # ASCII JSON escapes allow both invalid PostgreSQL strings to be tested.
                self.data["pages"][1]["text"] = text
                self.path.write_text(json.dumps(self.data, ensure_ascii=True), encoding="utf-8")
                with self.assertRaises(ManifestError):
                    load_manifest(self.path)

    def test_duplicate_json_keys_and_nonstandard_constants_are_rejected(self):
        for text in ('{"schema_version": 1, "schema_version": 2}', '{"schema_version": NaN}'):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                with self.assertRaises(ManifestError):
                    load_manifest(self.path)

    def test_result_identity_separates_provenance_from_content_and_settings(self):
        original = self.load()
        self.data["source"]["source_url"] = "https://example.org/another.pdf"
        self.data["processing"]["processed_at"] = "2026-10-22T01:00:00+00:00"
        changed = self.load()
        self.assertEqual(original.result_sha256, changed.result_sha256)
        self.assertNotEqual(original.source_metadata_sha256, changed.source_metadata_sha256)
        self.data["processing"]["ocr_settings"]["jobs"] = 1
        self.assertNotEqual(original.result_sha256, self.load().result_sha256)
