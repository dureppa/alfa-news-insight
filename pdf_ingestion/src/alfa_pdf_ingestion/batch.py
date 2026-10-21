"""Sequential, resumable preparation and a separate import of a batch snapshot."""

import fcntl
import json
import os
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

import psycopg

from alfa_pdf_ingestion.database import (
    database_error_message,
    find_processed_result,
    import_manifest,
    reuse_processed_result,
)
from alfa_pdf_ingestion.manifest import (
    _invalid_constant,
    _unique_object,
    canonical_sha256,
    load_manifest,
    manifest_processing_profile,
    with_source_metadata,
)
from alfa_pdf_ingestion.pipeline import (
    PreparationError,
    _sha256,
    get_processing_profile,
    prepare_pdf,
)

REPORT_VERSION = 2
BUNDLE_FILES = ("source.pdf", "searchable.pdf", "document.json")


class BatchError(ValueError):
    """Invalid batch input, report or output directory."""


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
        if not isinstance(data, dict):
            raise ValueError("Ожидался объект JSON.")
        return data
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise BatchError(f"Не удалось прочитать {path.name}.") from exc


def _write_json(path: Path, data: dict) -> None:
    # Replace the report atomically on the same filesystem, including on interruption.
    temp = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", prefix=".report-", dir=path.parent, delete=False
        ) as stream:
            temp = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


@contextmanager
def _batch_lock(root: Path):
    # The OS releases flock even on a killed process. Never unlink the lock inode.
    with (root / ".batch.lock").open("a") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise BatchError(
                "Эта выходная директория уже занята подготовкой или импортом."
            ) from exc
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def _within(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise BatchError("Нужен относительный путь артефакта внутри batch.")
    try:
        path = (root / relative).resolve()
    except RuntimeError as exc:
        raise BatchError("Циклическая ссылка вместо артефакта batch.") from exc
    if not path.is_relative_to(root):
        raise BatchError("Артефакт находится вне выходной директории batch.")
    return path


def _stored_profile(data: dict) -> dict:
    return manifest_processing_profile(data)


def _check_bundle(path: Path, source_sha: str, profile: dict):
    # A receipt is published only after all three artifacts have been validated.
    receipt = _read_json(path.parent / "bundle-receipt.json")
    if type(receipt.get("schema_version")) is not int or receipt["schema_version"] != 1:
        raise BatchError("Неизвестная версия контрольных сумм артефактов.")
    checksums = receipt.get("sha256")
    if not isinstance(checksums, dict) or set(checksums) != set(BUNDLE_FILES):
        raise BatchError("Не хватает контрольных сумм артефактов.")
    for name in BUNDLE_FILES:
        artifact = _within(path.parent, name)
        if _sha256(artifact) != checksums[name]:
            raise BatchError(f"Не совпала контрольная сумма {name}.")
    manifest = load_manifest(path)
    if manifest.data["source"]["sha256"] != source_sha:
        raise BatchError("SHA256 артефакта не соответствует входному файлу.")
    if canonical_sha256(_stored_profile(manifest.data)) != canonical_sha256(profile):
        raise BatchError("Профиль обработки артефакта отличается от ожидаемого.")
    return manifest


def prepare_directory(input_dir: Path, output_dir: Path, *, dsn: str | None = None) -> dict:
    """Reuse a complete DB result when requested, then try the local artifact cache."""
    source_root, root = input_dir.resolve(), output_dir.resolve()
    if not source_root.is_dir():
        raise BatchError("Входная директория не найдена.")
    if root == source_root:
        raise BatchError("Входная и выходная директории должны различаться.")
    sources = sorted(
        (p for p in source_root.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"),
        key=lambda p: p.name,
    )
    if not sources:
        raise BatchError("В директории нет PDF; вложенные каталоги не обходятся.")
    root.mkdir(parents=True, exist_ok=True)
    with _batch_lock(root):
        profile = get_processing_profile()
        profile_sha = canonical_sha256(profile)
        report = {
            "schema_version": REPORT_VERSION,
            "complete": False,
            "processing_profile": profile,
            "cache_rejected": 0,
            "entries": [],
        }
        _write_json(root / "batch-report.json", report)
        try:
            for source in sources:
                entry = {
                    "input_file": source.name,
                    "source": None,
                    "status": "failed",
                    "manifest": None,
                    "database_result": None,
                    "error": None,
                    "cache_rejected": 0,
                }
                report["entries"].append(entry)
                try:
                    source_sha = _sha256(source)
                    entry["source"] = {
                        "original_filename": source.name,
                        "sha256": source_sha,
                        "title": None,
                        "source_url": None,
                        "published_at": None,
                    }
                    if dsn is not None:
                        stored = find_processed_result(dsn, entry["source"], profile)
                        if stored is not None:
                            if _sha256(source) != source_sha:
                                raise BatchError(
                                    "Входной PDF изменился во время проверки PostgreSQL."
                                )
                            entry["database_result"] = asdict(stored)
                            entry["status"] = "stored"
                            print(f"{entry['input_file']}: stored", flush=True)
                            continue
                    parent = _within(root, f"artifacts/{source_sha}/{profile_sha}")
                    parent.mkdir(parents=True, exist_ok=True)
                    manifest_path = None
                    for attempt in sorted(parent.iterdir()):
                        if not attempt.name.startswith("run-"):
                            continue
                        try:
                            if attempt.is_symlink():
                                raise BatchError("Ссылка вместо каталога артефактов.")
                            _check_bundle(attempt / "document.json", source_sha, profile)
                        except (OSError, ValueError):
                            entry["cache_rejected"] += 1
                            report["cache_rejected"] += 1
                            continue
                        manifest_path = attempt / "document.json"
                        entry["status"] = "reused"
                        break
                    if manifest_path is None:
                        attempt = parent / f"run-{uuid4().hex}"
                        prepare_pdf(source, attempt)
                        manifest_path = attempt / "document.json"
                        manifest = load_manifest(manifest_path)
                        if (
                            manifest.data["source"]["sha256"] != source_sha
                            or canonical_sha256(_stored_profile(manifest.data)) != profile_sha
                        ):
                            raise BatchError(
                                "Входной файл или профиль изменился во время подготовки."
                            )
                        _write_json(
                            attempt / "bundle-receipt.json",
                            {
                                "schema_version": 1,
                                "sha256": {name: _sha256(attempt / name) for name in BUNDLE_FILES},
                            },
                        )
                        entry["status"] = "prepared"
                    entry["manifest"] = str(manifest_path.relative_to(root))
                except psycopg.Error as exc:
                    entry["error"] = database_error_message(exc)
                    print(f"{entry['input_file']}: failed", flush=True)
                    break  # A failed DB check must never silently turn into another OCR.
                except (OSError, PreparationError, ValueError) as exc:
                    entry["status"] = "failed"
                    entry["error"] = str(exc)
                print(f"{entry['input_file']}: {entry['status']}", flush=True)
            else:
                report["complete"] = True
        finally:
            _write_json(root / "batch-report.json", report)
        return report


def _preparation_report(root: Path) -> dict:
    report = _read_json(root / "batch-report.json")
    if type(report.get("schema_version")) is not int or report["schema_version"] not in (
        1,
        REPORT_VERSION,
    ):
        raise BatchError("Неизвестная версия batch-report.json.")
    if report.get("complete") is not True:
        raise BatchError("Подготовка прервана: сначала повторите prepare.")
    if not isinstance(report.get("processing_profile"), dict) or not isinstance(
        report.get("entries"), list
    ):
        raise BatchError("Некорректный отчёт подготовки batch.")
    if not report["entries"]:
        raise BatchError("Отчёт не содержит входных файлов.")
    for entry in report["entries"]:
        allowed = (
            ("prepared", "reused", "failed", "stored")
            if report["schema_version"] == 2
            else ("prepared", "reused", "failed")
        )
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("input_file"), str)
            or entry.get("status") not in allowed
        ):
            raise BatchError("Некорректный элемент отчёта подготовки.")
    return report


def _database_reference(item: dict) -> dict:
    reference = item.get("database_result")
    if (
        item.get("manifest") is not None
        or not isinstance(reference, dict)
        or set(reference) != {"document_id", "processing_result_id", "result_sha256", "page_count"}
    ):
        raise BatchError("Некорректная ссылка на результат PostgreSQL.")
    for field in ("document_id", "processing_result_id", "page_count"):
        if type(reference[field]) is not int or reference[field] <= 0:
            raise BatchError("Некорректный идентификатор или число страниц PostgreSQL.")
    digest = reference["result_sha256"]
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        raise BatchError("Некорректный SHA256 результата PostgreSQL.")
    return reference


def import_directory(dsn: str, root: Path) -> dict:
    """Import exactly the last completed preparation snapshot; never run OCR."""
    root = root.resolve()
    if not root.is_dir():
        raise BatchError("Директория batch не найдена.")
    with _batch_lock(root):
        prepared = _preparation_report(root)
        report = {"schema_version": REPORT_VERSION, "complete": False, "entries": []}
        # Check report writability before committing anything to the DB.
        _write_json(root / "import-report.json", report)
        try:
            for item in prepared["entries"]:
                entry = {"input_file": item["input_file"], "status": "not_prepared", "error": None}
                report["entries"].append(entry)
                if item["status"] == "failed":
                    entry["error"] = "PDF не подготовлен; см. batch-report.json."
                    continue
                try:
                    source = item.get("source")
                    if (
                        not isinstance(source, dict)
                        or source.get("original_filename") != item["input_file"]
                    ):
                        raise BatchError("Метаданные не соответствуют входному файлу.")
                    if item["status"] == "stored":
                        reference = _database_reference(item)
                        result = reuse_processed_result(
                            dsn,
                            source,
                            prepared["processing_profile"],
                            processing_result_id=reference["processing_result_id"],
                            result_sha256=reference["result_sha256"],
                        )
                    else:
                        path = _within(root, item.get("manifest"))
                        if path.name != "document.json":
                            raise BatchError("Ожидался путь к document.json.")
                        manifest = _check_bundle(
                            path, source.get("sha256"), prepared["processing_profile"]
                        )
                        result = import_manifest(dsn, with_source_metadata(manifest, source))
                    entry.update(asdict(result))
                    entry["status"] = "imported" if result.created_result else "existing"
                except psycopg.Error as exc:
                    # Never serialize driver messages: a malformed DSN can expose secrets.
                    entry["status"] = "failed"
                    entry["error"] = database_error_message(exc)
                    break
                except (OSError, ValueError) as exc:
                    entry["status"] = "failed"
                    entry["error"] = str(exc)
                print(f"{entry['input_file']}: {entry['status']}", flush=True)
            else:
                report["complete"] = True
        finally:
            _write_json(root / "import-report.json", report)
        return report
