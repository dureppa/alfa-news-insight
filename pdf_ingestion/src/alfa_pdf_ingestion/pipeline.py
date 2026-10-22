"""Prepare one PDF explicitly, without database, HTTP, or LLM side effects."""

import hashlib
import json
import shutil
import subprocess
from dataclasses import asdict
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from alfa_pdf_ingestion.models import (
    PageText,
    PreparedDocument,
    ProcessingMetadata,
    SourceMetadata,
)
from alfa_pdf_ingestion.quality import RULESET_VERSION, check_quality

# Bump for changes to preparation semantics, independently of CLI/package releases.
PDF_PROCESSING_VERSION = "0.3.1"

LANGUAGES = ("rus", "eng")
OCR_SETTINGS = {
    "skip_text": True,
    "output_type": "pdf",
    "optimize": 0,
    "oversample": 300,
    "jobs": 4,
    "progress_bar": False,
}


class PreparationError(RuntimeError):
    """An expected input, dependency, OCR, or output error."""


def _read_pages(path: Path) -> list[PageText]:
    with path.open("rb") as stream:
        reader = PdfReader(stream)
        if reader.is_encrypted:
            raise PreparationError("Зашифрованные PDF пока не поддерживаются.")
        return [
            PageText(page_number=number, text=page.extract_text() or "")
            for number, page in enumerate(reader.pages, start=1)
        ]


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _tesseract_version() -> str:
    try:
        result = subprocess.run(
            ["tesseract", "--version"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
        lines = result.stdout.splitlines()
        if not lines or not lines[0].strip():
            raise PreparationError("Tesseract не сообщил версию.")
        return lines[0].strip()
    except (OSError, subprocess.SubprocessError) as exc:
        raise PreparationError(f"Не удалось определить версию Tesseract: {exc}") from exc


def get_processing_profile() -> dict:
    """Only properties that affect preparation; no timestamps or source metadata."""
    return {
        "schema_version": 2,
        "ruleset_version": RULESET_VERSION,
        "pipeline_version": PDF_PROCESSING_VERSION,
        "ocrmypdf_version": version("ocrmypdf"),
        "tesseract_version": _tesseract_version(),
        "pypdf_version": version("pypdf"),
        "languages": list(LANGUAGES),
        "ocr_settings": dict(OCR_SETTINGS),
    }


def _run_ocr(source: Path, destination: Path) -> str:
    # Import the engine only when preparation is explicitly requested.
    import ocrmypdf
    import pikepdf
    from ocrmypdf.exceptions import ExitCodeException

    try:
        # pypdf can recover pages that the OCR backend cannot see. Reject this
        # before OCRmyPDF tries to start a zero-worker pool and leaks a thread.
        with pikepdf.Pdf.open(source) as pdf:
            if not len(pdf.pages):
                raise PreparationError("OCR-движок не обнаружил страниц в PDF.")
        exit_code = ocrmypdf.ocr(
            source,
            destination,
            language=list(LANGUAGES),
            **OCR_SETTINGS,
        )
        if exit_code != 0:
            raise PreparationError(f"OCRmyPDF завершился с кодом {exit_code}.")
        return _tesseract_version()
    except (
        ExitCodeException,
        pikepdf.PdfError,
        pikepdf.PasswordError,
        OSError,
        subprocess.SubprocessError,
    ) as exc:
        raise PreparationError(f"Ошибка OCR: {exc}") from exc


def _publish(staging: Path, output: Path) -> None:
    # mkdir claims the output path exclusively, including concurrent invocations.
    # The manifest is moved last, so it never points at missing output files.
    output.mkdir()
    try:
        for name in ("source.pdf", "searchable.pdf", "document.json"):
            (staging / name).replace(output / name)
    except BaseException:
        # This invocation created the directory. Preserve the original failure.
        shutil.rmtree(output, ignore_errors=True)
        raise


def prepare_pdf(
    source: Path,
    output_dir: Path,
    *,
    title: str | None = None,
    source_url: str | None = None,
    published_at: date | None = None,
) -> PreparedDocument:
    """Create a new output directory; keep the source and existing outputs intact."""
    source = source.resolve()
    output = output_dir.absolute()
    if not source.is_file():
        raise PreparationError(f"Исходный файл не найден: {source}")
    if output.exists() or output.is_symlink():
        raise PreparationError(f"Каталог результата уже существует: {output}")

    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=f".{output.name}-", dir=output.parent) as temp:
            staging = Path(temp)
            original = staging / "source.pdf"
            shutil.copyfile(source, original)
            original_pages = _read_pages(original)
            if not original_pages:
                raise PreparationError("PDF не содержит страниц.")

            searchable = staging / "searchable.pdf"
            tesseract_version = _run_ocr(original, searchable)
            # A sidecar can omit skipped text pages. Read every page of the PDF.
            pages = _read_pages(searchable)
            if len(pages) != len(original_pages):
                raise PreparationError("После OCR изменилось число страниц.")

            document = PreparedDocument(
                schema_version=2,
                source=SourceMetadata(
                    original_filename=source.name,
                    sha256=_sha256(original),
                    title=title,
                    source_url=source_url,
                    published_at=published_at.isoformat() if published_at else None,
                ),
                processing=ProcessingMetadata(
                    pipeline_version=PDF_PROCESSING_VERSION,
                    ocrmypdf_version=version("ocrmypdf"),
                    tesseract_version=tesseract_version,
                    pypdf_version=version("pypdf"),
                    languages=LANGUAGES,
                    ocr_settings=dict(OCR_SETTINGS),
                    processed_at=datetime.now(UTC).isoformat(),
                ),
                review_status="unreviewed",
                pages=pages,
                quality=check_quality(pages),
            )
            (staging / "document.json").write_text(
                json.dumps(asdict(document), ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            _publish(staging, output)
            return document
    except (OSError, PdfReadError) as exc:
        raise PreparationError(f"Не удалось подготовить PDF: {exc}") from exc
