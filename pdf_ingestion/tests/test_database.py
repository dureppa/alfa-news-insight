"""Real PostgreSQL checks, enabled explicitly with PDF_TEST_DATABASE_URL.

Use a disposable test database. No DROP/TRUNCATE: cleanup targets only the hashes
of this test's synthetic PDFs, which contain randomly generated metadata.
"""

import copy
import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psycopg
from alfa_pdf_ingestion.database import (
    find_processed_result,
    import_manifest,
    initialize_database,
    reuse_processed_result,
)
from alfa_pdf_ingestion.manifest import ManifestError, load_manifest, manifest_processing_profile
from manifest_fixtures import make_bundle, write_manifest

DSN = os.environ.get("PDF_TEST_DATABASE_URL")


@unittest.skipUnless(DSN, "Нужен PDF_TEST_DATABASE_URL отдельной тестовой БД")
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        initialize_database(DSN)
        initialize_database(DSN)

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.path, self.data = make_bundle(Path(self.temp.name))
        self.hashes = {self.data["source"]["sha256"]}
        self.connection = psycopg.connect(DSN, autocommit=True)

    def tearDown(self):
        try:
            with self.connection.transaction():
                for value in self.hashes:
                    self.connection.execute(
                        "DELETE FROM pdf_ingestion.pages p USING pdf_ingestion.processing_results r, "
                        "pdf_ingestion.documents d WHERE p.processing_result_id = r.id "
                        "AND r.document_id = d.id AND d.source_sha256 = %s",
                        (value,),
                    )
                    self.connection.execute(
                        "DELETE FROM pdf_ingestion.processing_results WHERE document_id IN "
                        "(SELECT id FROM pdf_ingestion.documents WHERE source_sha256 = %s)",
                        (value,),
                    )
                    self.connection.execute(
                        "DELETE FROM pdf_ingestion.publications WHERE document_id IN "
                        "(SELECT id FROM pdf_ingestion.documents WHERE source_sha256 = %s)",
                        (value,),
                    )
                    self.connection.execute(
                        "DELETE FROM pdf_ingestion.documents WHERE source_sha256 = %s", (value,)
                    )
        finally:
            self.connection.close()
            self.temp.cleanup()

    def load(self):
        write_manifest(self.path, self.data)
        return load_manifest(self.path)

    def count(self, table, document_id):
        # The identifier comes only from fixed test code, never the fixture payload.
        from psycopg import sql

        return self.connection.execute(
            sql.SQL("SELECT count(*) FROM pdf_ingestion.{} WHERE document_id = %s").format(
                sql.Identifier(table)
            ),
            (document_id,),
        ).fetchone()[0]

    def test_roundtrip_preserves_pages_source_processing_and_quality(self):
        result = import_manifest(DSN, self.load())
        pages = self.connection.execute(
            "SELECT page_number, raw_text FROM pdf_ingestion.pages "
            "WHERE processing_result_id = %s ORDER BY page_number",
            (result.processing_result_id,),
        ).fetchall()
        self.assertEqual(pages, [(p["page_number"], p["text"]) for p in self.data["pages"]])
        source = self.connection.execute(
            "SELECT source_metadata FROM pdf_ingestion.publications WHERE id = %s",
            (result.publication_id,),
        ).fetchone()[0]
        row = self.connection.execute(
            "SELECT processing_metadata, quality, review_status FROM pdf_ingestion.processing_results "
            "WHERE id = %s",
            (result.processing_result_id,),
        ).fetchone()
        self.assertEqual(source, self.data["source"])
        self.assertEqual(row, (self.data["processing"], self.data["quality"], "unreviewed"))

    def test_repeat_has_the_same_ids_and_no_duplicate_rows(self):
        first = import_manifest(DSN, self.load())
        second = import_manifest(DSN, self.load())
        self.assertEqual(first.processing_result_id, second.processing_result_id)
        self.assertEqual(first.publication_id, second.publication_id)
        self.assertFalse(second.created_result)
        self.assertEqual(self.count("publications", first.document_id), 1)
        self.assertEqual(self.count("processing_results", first.document_id), 1)
        self.assertEqual(
            self.connection.execute(
                "SELECT count(*) FROM pdf_ingestion.pages WHERE processing_result_id = %s",
                (first.processing_result_id,),
            ).fetchone()[0],
            2,
        )

    def test_other_source_reuses_content_without_overwriting_the_first_source(self):
        original_source = copy.deepcopy(self.data["source"])
        first = import_manifest(DSN, self.load())
        self.data["source"].update(
            source_url="https://example.org/second.pdf", published_at="2026-10-20"
        )
        second = import_manifest(DSN, self.load())
        self.assertEqual(first.processing_result_id, second.processing_result_id)
        self.assertNotEqual(first.publication_id, second.publication_id)
        self.assertEqual(self.count("publications", first.document_id), 2)
        self.assertEqual(
            self.connection.execute(
                "SELECT source_metadata FROM pdf_ingestion.publications WHERE id = %s",
                (first.publication_id,),
            ).fetchone()[0],
            original_source,
        )

    def test_timestamp_alone_does_not_duplicate_the_result(self):
        first = import_manifest(DSN, self.load())
        self.data["processing"]["processed_at"] = "2026-10-22T01:00:00+00:00"
        second = import_manifest(DSN, self.load())
        self.assertEqual(first.processing_result_id, second.processing_result_id)
        self.assertFalse(second.created_result)

    def test_changed_settings_and_text_preserve_previous_versions(self):
        first = import_manifest(DSN, self.load())
        self.data["processing"]["ocr_settings"]["jobs"] = 1
        second = import_manifest(DSN, self.load())
        self.data["pages"][1]["text"] = "New extracted text"
        third = import_manifest(DSN, self.load())
        self.assertEqual(len({r.processing_result_id for r in (first, second, third)}), 3)
        self.assertEqual(self.count("processing_results", first.document_id), 3)
        self.assertEqual(
            self.connection.execute(
                "SELECT raw_text FROM pdf_ingestion.pages "
                "WHERE processing_result_id = %s AND page_number = 2",
                (first.processing_result_id,),
            ).fetchone()[0],
            "",
        )

    def test_legacy_quality_is_sql_null_and_does_not_approve_document(self):
        self.data["schema_version"] = 1
        del self.data["quality"]
        result = import_manifest(DSN, self.load())
        row = self.connection.execute(
            "SELECT quality IS NULL, review_status FROM pdf_ingestion.processing_results WHERE id = %s",
            (result.processing_result_id,),
        ).fetchone()
        self.assertEqual(row, (True, "unreviewed"))

    def test_two_concurrent_importers_do_not_duplicate_pages(self):
        manifest = self.load()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: import_manifest(DSN, manifest), range(2)))
        self.assertEqual(sum(result.created_result for result in results), 1)
        self.assertEqual(results[0].processing_result_id, results[1].processing_result_id)
        self.assertEqual(self.count("processing_results", results[0].document_id), 1)

    def test_database_error_after_a_page_insert_rolls_back_everything(self):
        def fail_after_first_page(cursor, result_id, pages):
            for _ in range(2):
                cursor.execute(
                    "INSERT INTO pdf_ingestion.pages VALUES (%s, %s, %s)",
                    (result_id, 1, pages[0]["text"]),
                )

        with (
            patch("alfa_pdf_ingestion.database._insert_pages", side_effect=fail_after_first_page),
            self.assertRaises(psycopg.errors.UniqueViolation),
        ):
            import_manifest(DSN, self.load())
        count = self.connection.execute(
            "SELECT count(*) FROM pdf_ingestion.documents WHERE source_sha256 = %s",
            (self.data["source"]["sha256"],),
        ).fetchone()[0]
        self.assertEqual(count, 0)

    def test_same_url_with_new_file_creates_another_document(self):
        self.data["source"]["source_url"] = "https://example.org/report.pdf"
        first = import_manifest(DSN, self.load())
        self.path, self.data = make_bundle(self.path.parent)
        self.hashes.add(self.data["source"]["sha256"])
        self.data["source"]["source_url"] = "https://example.org/report.pdf"
        second = import_manifest(DSN, self.load())
        self.assertNotEqual(first.document_id, second.document_id)

    def test_lookup_checks_complete_latest_result_and_misses_other_source_or_profile(self):
        first = import_manifest(DSN, self.load())
        source, profile = copy.deepcopy(self.data["source"]), manifest_processing_profile(self.data)
        found = find_processed_result(DSN, source, profile)
        self.assertEqual(
            (found.document_id, found.processing_result_id, found.page_count),
            (first.document_id, first.processing_result_id, 2),
        )
        self.assertEqual(self.count("publications", first.document_id), 1)
        self.assertIsNone(find_processed_result(DSN, {**source, "sha256": "f" * 64}, profile))
        different = copy.deepcopy(profile)
        different["ocr_settings"]["jobs"] += 1
        self.assertIsNone(find_processed_result(DSN, source, different))

        self.data["pages"][1]["text"] = "Another extraction with the same profile"
        latest = import_manifest(DSN, self.load())
        found = find_processed_result(DSN, source, profile)
        self.assertEqual(found.processing_result_id, latest.processing_result_id)
        self.assertGreater(latest.processing_result_id, first.processing_result_id)

        self.data["schema_version"] = 1
        del self.data["quality"]
        legacy = import_manifest(DSN, self.load())
        legacy_profile = manifest_processing_profile(self.data)
        self.assertIsNone(legacy_profile["ruleset_version"])
        self.assertEqual(
            find_processed_result(DSN, source, legacy_profile).processing_result_id,
            legacy.processing_result_id,
        )
        self.assertEqual(
            find_processed_result(DSN, source, profile).processing_result_id,
            latest.processing_result_id,
        )

    def test_lookup_rejects_corrupt_text_and_incomplete_pages_in_matching_result(self):
        result = import_manifest(DSN, self.load())
        source, profile = self.data["source"], manifest_processing_profile(self.data)
        self.connection.execute(
            "UPDATE pdf_ingestion.pages SET raw_text = 'changed raw text' "
            "WHERE processing_result_id = %s AND page_number = 2",
            (result.processing_result_id,),
        )
        with self.assertRaises(ManifestError):
            find_processed_result(DSN, source, profile)
        self.connection.execute(
            "UPDATE pdf_ingestion.pages SET raw_text = '' "
            "WHERE processing_result_id = %s AND page_number = 2",
            (result.processing_result_id,),
        )
        self.connection.execute(
            "UPDATE pdf_ingestion.pages SET page_number = 3 "
            "WHERE processing_result_id = %s AND page_number = 2",
            (result.processing_result_id,),
        )
        with self.assertRaises(ManifestError):
            find_processed_result(DSN, source, profile)
        self.connection.execute(
            "DELETE FROM pdf_ingestion.pages WHERE processing_result_id = %s AND page_number = 3",
            (result.processing_result_id,),
        )
        with self.assertRaises(ManifestError):
            find_processed_result(DSN, source, profile)

    def test_reuse_adds_only_current_publication_and_preserves_existing_result_pages(self):
        first = import_manifest(DSN, self.load())
        original_source = copy.deepcopy(self.data["source"])
        source = {
            **original_source,
            "original_filename": "renamed.pdf",
            "title": "Current source",
            "source_url": "https://example.org/renamed.pdf",
            "published_at": "2026-10-22",
        }
        profile = manifest_processing_profile(self.data)
        found = find_processed_result(DSN, source, profile)
        before_pages = self.connection.execute(
            "SELECT page_number, raw_text FROM pdf_ingestion.pages "
            "WHERE processing_result_id = %s ORDER BY page_number",
            (first.processing_result_id,),
        ).fetchall()
        reused = reuse_processed_result(
            DSN,
            source,
            profile,
            processing_result_id=found.processing_result_id,
            result_sha256=found.result_sha256,
        )
        repeated = reuse_processed_result(
            DSN,
            source,
            profile,
            processing_result_id=found.processing_result_id,
            result_sha256=found.result_sha256,
        )
        self.assertFalse(reused.created_result)
        self.assertEqual(reused.processing_result_id, first.processing_result_id)
        self.assertNotEqual(reused.publication_id, first.publication_id)
        self.assertEqual(reused.publication_id, repeated.publication_id)
        self.assertEqual(self.count("processing_results", first.document_id), 1)
        self.assertEqual(self.count("publications", first.document_id), 2)
        self.assertEqual(
            self.connection.execute(
                "SELECT source_metadata FROM pdf_ingestion.publications WHERE id = %s",
                (first.publication_id,),
            ).fetchone()[0],
            original_source,
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT source_metadata FROM pdf_ingestion.publications WHERE id = %s",
                (reused.publication_id,),
            ).fetchone()[0],
            source,
        )
        self.assertEqual(
            self.connection.execute(
                "SELECT page_number, raw_text FROM pdf_ingestion.pages "
                "WHERE processing_result_id = %s ORDER BY page_number",
                (reused.processing_result_id,),
            ).fetchall(),
            before_pages,
        )

    def test_reuse_revalidates_saved_hash_pages_profile_and_missing_reference(self):
        result = import_manifest(DSN, self.load())
        source = {**self.data["source"], "original_filename": "not-imported.pdf"}
        profile = manifest_processing_profile(self.data)
        found = find_processed_result(DSN, source, profile)
        reference = {
            "processing_result_id": found.processing_result_id,
            "result_sha256": found.result_sha256,
        }
        self.connection.execute(
            "UPDATE pdf_ingestion.pages SET raw_text = 'changed after lookup' "
            "WHERE processing_result_id = %s AND page_number = 2",
            (result.processing_result_id,),
        )
        with self.assertRaises(ManifestError):
            reuse_processed_result(DSN, source, profile, **reference)
        self.connection.execute(
            "UPDATE pdf_ingestion.pages SET raw_text = '' "
            "WHERE processing_result_id = %s AND page_number = 2",
            (result.processing_result_id,),
        )
        self.connection.execute(
            "UPDATE pdf_ingestion.processing_results SET result_sha256 = %s WHERE id = %s",
            ("0" * 64, result.processing_result_id),
        )
        with self.assertRaises(ManifestError):
            reuse_processed_result(DSN, source, profile, **reference)
        self.connection.execute(
            "UPDATE pdf_ingestion.processing_results SET result_sha256 = %s WHERE id = %s",
            (found.result_sha256, result.processing_result_id),
        )
        different = copy.deepcopy(profile)
        different["ocr_settings"]["jobs"] += 1
        with self.assertRaises(ManifestError):
            reuse_processed_result(DSN, source, different, **reference)
        self.connection.execute(
            "DELETE FROM pdf_ingestion.pages WHERE processing_result_id = %s",
            (result.processing_result_id,),
        )
        self.connection.execute(
            "DELETE FROM pdf_ingestion.processing_results WHERE id = %s",
            (result.processing_result_id,),
        )
        with self.assertRaises(ManifestError):
            reuse_processed_result(DSN, source, profile, **reference)
        self.assertEqual(self.count("publications", result.document_id), 1)
