import io
import os
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psycopg
from alfa_pdf_ingestion.db_cli import main
from manifest_fixtures import make_bundle, write_manifest


class DatabaseCliTests(unittest.TestCase):
    def test_missing_database_url_does_not_connect(self):
        error = io.StringIO()
        with (
            patch.dict(os.environ, {}, clear=True),
            redirect_stderr(error),
            patch("alfa_pdf_ingestion.db_cli.initialize_database") as initialize,
        ):
            self.assertEqual(main(["init"]), 1)
        initialize.assert_not_called()
        self.assertIn("DATABASE_URL", error.getvalue())

    def test_invalid_bundle_is_rejected_before_database_access(self):
        with TemporaryDirectory() as root:
            path, data = make_bundle(Path(root))
            data["pages"][1]["page_number"] = 3
            write_manifest(path, data)
            with (
                patch.dict(os.environ, {"DATABASE_URL": "unused"}),
                patch("alfa_pdf_ingestion.db_cli.import_manifest") as importer,
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(["import", str(path)]), 1)
            importer.assert_not_called()

    def test_driver_error_does_not_disclose_dsn_or_password(self):
        error = io.StringIO()
        with (
            patch.dict(os.environ, {"DATABASE_URL": "password=very-secret"}),
            patch(
                "alfa_pdf_ingestion.db_cli.initialize_database",
                side_effect=psycopg.OperationalError("password=very-secret"),
            ),
            redirect_stderr(error),
        ):
            self.assertEqual(main(["init"]), 1)
        self.assertNotIn("very-secret", error.getvalue())
