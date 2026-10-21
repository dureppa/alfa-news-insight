"""Small synthetic preparation bundles; no bank documents in test data."""

import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from alfa_pdf_ingestion.models import PageText
from alfa_pdf_ingestion.quality import check_quality
from pypdf import PdfWriter


def make_bundle(root: Path, *, schema=2):
    writer = PdfWriter()
    writer.add_blank_page(width=100, height=100)
    writer.add_blank_page(width=100, height=100)
    writer.add_metadata({"/Subject": str(uuid4())})
    source = root / "source.pdf"
    with source.open("wb") as stream:
        writer.write(stream)
    pages = [PageText(1, "😀 Премия 806n\r\nСтавка 10%"), PageText(2, "")]
    data = {
        "schema_version": schema,
        "source": {
            "original_filename": "пример.pdf",
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            "title": None,
            "source_url": None,
            "published_at": None,
        },
        "processing": {
            "pipeline_version": "0.2.0",
            "ocrmypdf_version": "17.13.0",
            "tesseract_version": "test",
            "pypdf_version": "6.21.1",
            "languages": ["rus", "eng"],
            "ocr_settings": {"skip_text": True, "jobs": 4},
            "processed_at": "2026-10-21T01:00:00+00:00",
        },
        "review_status": "unreviewed",
        "pages": [asdict(page) for page in pages],
    }
    if schema == 2:
        data["quality"] = asdict(check_quality(pages))
    path = root / "document.json"
    write_manifest(path, data)
    return path, data


def write_manifest(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
