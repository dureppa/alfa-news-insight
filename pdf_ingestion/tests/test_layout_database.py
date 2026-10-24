"""Layout migration and immutable import against an explicit dedicated *_test DB."""

import copy
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
from alfa_pdf_ingestion.database import import_manifest, initialize_database
from alfa_pdf_ingestion.layout import prepare_layout
from alfa_pdf_ingestion.layout_db import import_layout
from alfa_pdf_ingestion.manifest import ManifestError, load_manifest
from psycopg.conninfo import conninfo_to_dict
from test_layout import layout_bundle

DSN = os.environ.get("PDF_TEST_DATABASE_URL")


@unittest.skipUnless(DSN, "Нужна отдельная PDF_TEST_DATABASE_URL с суффиксом _test")
class LayoutDatabaseTests(unittest.TestCase):
    def test_import_is_additive_idempotent_and_versions_remain_readable(self) -> None:
        assert DSN is not None
        if not str(conninfo_to_dict(DSN).get("dbname", "")).endswith("_test"):
            self.fail("Layout SQL tests require a database ending in _test")
        initialize_database(DSN)
        initialize_database(DSN)
        with TemporaryDirectory() as tmp, psycopg.connect(DSN, autocommit=True) as c:
            root = Path(tmp)
            path, _ = layout_bundle(root)
            parent = load_manifest(path)
            layer = prepare_layout(root, root / "layout")
            with self.assertRaises(ManifestError):
                import_layout(DSN, layer, parent)
            raw = import_manifest(DSN, parent)
            try:
                before = c.execute(
                    "SELECT page_number,raw_text FROM pdf_ingestion.pages WHERE processing_result_id=%s ORDER BY page_number",
                    (raw.processing_result_id,),
                ).fetchall()
                first = import_layout(DSN, layer, parent)
                self.assertTrue(first.created)
                again = import_layout(DSN, layer, parent)
                self.assertFalse(again.created)
                self.assertEqual(first.layout_result_id, again.layout_result_id)
                newer = copy.deepcopy(layer)
                newer["profile"]["x_tolerance"] = 3
                second = import_layout(DSN, newer, parent)
                self.assertNotEqual(first.layout_result_id, second.layout_result_id)
                self.assertEqual(
                    c.execute(
                        "SELECT payload FROM pdf_ingestion.layout_results WHERE id=%s",
                        (first.layout_result_id,),
                    ).fetchone()[0],
                    layer,
                )
                self.assertEqual(
                    c.execute(
                        "SELECT page_number,raw_text FROM pdf_ingestion.pages WHERE processing_result_id=%s ORDER BY page_number",
                        (raw.processing_result_id,),
                    ).fetchall(),
                    before,
                )
                self.assertFalse(import_manifest(DSN, parent).created_result)
            finally:
                c.execute(
                    "DELETE FROM pdf_ingestion.layout_results WHERE processing_result_id=%s",
                    (raw.processing_result_id,),
                )
                c.execute(
                    "DELETE FROM pdf_ingestion.pages WHERE processing_result_id=%s",
                    (raw.processing_result_id,),
                )
                c.execute(
                    "DELETE FROM pdf_ingestion.processing_results WHERE id=%s",
                    (raw.processing_result_id,),
                )
                c.execute(
                    "DELETE FROM pdf_ingestion.publications WHERE document_id=%s",
                    (raw.document_id,),
                )
                c.execute("DELETE FROM pdf_ingestion.documents WHERE id=%s", (raw.document_id,))
