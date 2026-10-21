"""Validate an existing preparation bundle without changing it or running OCR."""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path


class ManifestError(ValueError):
    """The bundle cannot be imported without losing or misrepresenting data."""


@dataclass(frozen=True)
class ValidatedManifest:
    data: dict
    source_metadata_sha256: str
    result_sha256: str


def canonical_sha256(value: object) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _object(value, keys: set[str], location: str):
    if not isinstance(value, dict) or set(value) != keys:
        raise ManifestError(f"Неверный набор полей: {location}.")


def _text(value, location: str, *, nullable=False):
    if nullable and value is None:
        return
    if not isinstance(value, str):
        raise ManifestError(f"Ожидалась строка: {location}.")


def _integer(value, location: str):
    if type(value) is not int:
        raise ManifestError(f"Ожидалось целое число: {location}.")


def _check_strings(value):
    if isinstance(value, str):
        if "\x00" in value:
            raise ManifestError("NUL не поддерживается PostgreSQL text/jsonb.")
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ManifestError("Некорректная последовательность Unicode.") from exc
    elif isinstance(value, list):
        for item in value:
            _check_strings(item)
    elif isinstance(value, dict):
        for key, item in value.items():
            _check_strings(key)
            _check_strings(item)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError(f"Повторное поле JSON: {key}.")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ManifestError(f"Недопустимая константа JSON: {value}.")


def _validate(data: dict):
    if not isinstance(data, dict):
        raise ManifestError("Корень JSON должен быть объектом.")
    schema = data.get("schema_version")
    if type(schema) is not int or schema not in (1, 2):
        raise ManifestError("Поддерживаются schema_version 1 и 2.")
    keys = {"schema_version", "source", "processing", "review_status", "pages"}
    _object(data, keys | ({"quality"} if schema == 2 else set()), "document")
    _check_strings(data)

    source = data["source"]
    _object(
        source, {"original_filename", "sha256", "title", "source_url", "published_at"}, "source"
    )
    _text(source["original_filename"], "source.original_filename")
    if not source["original_filename"]:
        raise ManifestError("Пустое имя исходного файла.")
    if not isinstance(source["sha256"], str) or not re.fullmatch(r"[0-9a-f]{64}", source["sha256"]):
        raise ManifestError("source.sha256 должен быть SHA256 в нижнем регистре.")
    for field in ("title", "source_url", "published_at"):
        _text(source[field], f"source.{field}", nullable=True)
    if source["published_at"] is not None:
        try:
            if date.fromisoformat(source["published_at"]).isoformat() != source["published_at"]:
                raise ValueError
        except ValueError as exc:
            raise ManifestError("Дата публикации должна иметь формат YYYY-MM-DD.") from exc

    processing = data["processing"]
    _object(
        processing,
        {
            "pipeline_version",
            "ocrmypdf_version",
            "tesseract_version",
            "pypdf_version",
            "languages",
            "ocr_settings",
            "processed_at",
        },
        "processing",
    )
    for field in ("pipeline_version", "ocrmypdf_version", "tesseract_version", "pypdf_version"):
        _text(processing[field], f"processing.{field}")
        if not processing[field]:
            raise ManifestError(f"Пустая версия: processing.{field}.")
    languages = processing["languages"]
    if (
        not isinstance(languages, list)
        or not languages
        or not all(isinstance(v, str) and v for v in languages)
    ):
        raise ManifestError("Нужен непустой список языков OCR.")
    settings = processing["ocr_settings"]
    if not isinstance(settings, dict) or not all(
        type(v) in (str, int, bool) for v in settings.values()
    ):
        raise ManifestError("Неверные настройки OCR.")
    _text(processing["processed_at"], "processing.processed_at")
    try:
        timestamp = datetime.fromisoformat(processing["processed_at"])
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError
    except ValueError as exc:
        raise ManifestError("Время обработки должно включать часовой пояс.") from exc
    if data["review_status"] != "unreviewed":
        raise ManifestError("Импортёр принимает только сырой результат со статусом unreviewed.")

    pages = data["pages"]
    if not isinstance(pages, list) or not pages:
        raise ManifestError("Нужен непустой список страниц.")
    for expected, page in enumerate(pages, start=1):
        _object(page, {"page_number", "text"}, "pages[]")
        _integer(page["page_number"], "pages[].page_number")
        if page["page_number"] != expected:
            raise ManifestError("Страницы должны идти подряд, начиная с 1, включая пустые.")
        _text(page["text"], "pages[].text")

    if schema == 1:
        return
    quality = data["quality"]
    _object(quality, {"ruleset_version", "issues"}, "quality")
    _text(quality["ruleset_version"], "quality.ruleset_version")
    if not quality["ruleset_version"] or not isinstance(quality["issues"], list):
        raise ManifestError("Неверный отчёт качества.")
    for issue in quality["issues"]:
        _object(
            issue,
            {"rule_id", "category", "page_number", "start", "end", "text", "message"},
            "quality.issues[]",
        )
        for field in ("rule_id", "category", "text", "message"):
            _text(issue[field], f"quality.issues[].{field}")
        for field in ("page_number", "start", "end"):
            _integer(issue[field], f"quality.issues[].{field}")
        if issue["category"] not in ("number", "unit", "period"):
            raise ManifestError("Неизвестная категория предупреждения.")
        number, start, end = issue["page_number"], issue["start"], issue["end"]
        if not 1 <= number <= len(pages):
            raise ManifestError("Предупреждение ссылается на отсутствующую страницу.")
        text = pages[number - 1]["text"]
        if not 0 <= start < end <= len(text) or text[start:end] != issue["text"]:
            raise ManifestError("Позиция предупреждения не соответствует исходному тексту.")


def validate_manifest_data(data: dict) -> ValidatedManifest:
    """Validate reconstructed/file data; verifying source bytes remains a separate step."""
    try:
        _validate(data)
    except RecursionError as exc:
        raise ManifestError("Слишком глубокая структура данных документа.") from exc
    # The timestamp is provenance, not a reason to duplicate an identical result.
    result = {key: value for key, value in data.items() if key not in {"source", "processing"}}
    result["processing"] = {
        key: value for key, value in data["processing"].items() if key != "processed_at"
    }
    return ValidatedManifest(data, canonical_sha256(data["source"]), canonical_sha256(result))


def manifest_processing_profile(data: dict) -> dict:
    """Return the cache profile of validated data, without source metadata or time."""
    return {
        "schema_version": data["schema_version"],
        "ruleset_version": data.get("quality", {}).get("ruleset_version"),
        **{key: value for key, value in data["processing"].items() if key != "processed_at"},
    }


def load_manifest(path: Path) -> ValidatedManifest:
    """Read schema 1/2 and verify the sibling source.pdf hash before DB access."""
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
        manifest = validate_manifest_data(data)
        with (path.parent / "source.pdf").open("rb") as stream:
            actual_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ManifestError("Не удалось прочитать document.json и соседний source.pdf.") from exc
    if actual_hash != data["source"]["sha256"]:
        raise ManifestError("SHA256 source.pdf не совпадает с document.json.")
    return manifest


def with_source_metadata(manifest: ValidatedManifest, source: dict) -> ValidatedManifest:
    """Bind a cached result to this input's metadata without rewriting raw JSON."""
    if source.get("sha256") != manifest.data["source"]["sha256"]:
        raise ManifestError("Нельзя заменить SHA256 исходного документа.")
    data = {**manifest.data, "source": dict(source)}
    return validate_manifest_data(data)
