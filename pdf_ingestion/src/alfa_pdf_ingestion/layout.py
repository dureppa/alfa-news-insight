"""Versioned coordinates over an existing OCR bundle; never rewrite its raw text."""

import hashlib
import json
import math
import re
import shutil
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from importlib.metadata import version
from itertools import pairwise
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from typing import Literal

import pdfplumber
from pypdf import PdfReader

from alfa_pdf_ingestion.manifest import (
    ManifestError,
    ValidatedManifest,
    _check_strings,
    _invalid_constant,
    _object,
    _unique_object,
    canonical_sha256,
    load_manifest,
)

LAYOUT_VERSION = "pdf-layout-1"
Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class Word:
    id: str
    text: str
    bbox: Box


@dataclass(frozen=True)
class Block:
    id: str
    word_ids: tuple[str, ...]
    text: str
    bbox: Box
    column: int | None
    kind: Literal["text", "numeric_region", "unknown"]


@dataclass(frozen=True)
class PageLayout:
    page_number: int
    width: float
    height: float
    raw_text: str
    words: tuple[Word, ...]
    blocks: tuple[Block, ...]
    reading_order: tuple[str, ...]
    gutter: float | None
    review_flags: tuple[str, ...]


def layout_profile() -> dict:
    return {
        "layout_version": LAYOUT_VERSION,
        "pdfplumber_version": version("pdfplumber"),
        "pdfminer_version": version("pdfminer.six"),
        "pypdf_version": version("pypdf"),
        "x_tolerance": 2,
        "y_tolerance": 3,
        "minimum_column_gap": 12,
        "minimum_column_support": 6,
        "maximum_numeric_word_share": 0.3,
        "header_fraction": 0.1,
        "large_header_fraction": 0.2,
        "large_header_height_ratio": 1.4,
        "numeric_review_min_rows": 3,
    }


def _box(words: list[Word]) -> Box:
    return (
        min(w.bbox[0] for w in words),
        min(w.bbox[1] for w in words),
        max(w.bbox[2] for w in words),
        max(w.bbox[3] for w in words),
    )


def _lines(words: tuple[Word, ...]) -> list[list[Word]]:
    if not words:
        return []
    tolerance = max(1.0, median(w.bbox[3] - w.bbox[1] for w in words) * 0.45)
    lines: list[list[Word]] = []
    for word in sorted(words, key=lambda w: ((w.bbox[1] + w.bbox[3]) / 2, w.bbox[0])):
        center = (word.bbox[1] + word.bbox[3]) / 2
        if (
            not lines
            or abs(center - median((w.bbox[1] + w.bbox[3]) / 2 for w in lines[-1])) > tolerance
        ):
            lines.append([])
        lines[-1].append(word)
    return [sorted(line, key=lambda w: w.bbox[0]) for line in lines]


def _numeric(word: Word) -> bool:
    return bool(re.search(r"\d", word.text))


def _gutter(lines: list[list[Word]], width: float, height: float) -> float | None:
    words = [w for line in lines for w in line if height * 0.12 < w.bbox[1] < height * 0.94]
    if not words or sum(map(_numeric, words)) / len(words) > 0.3:
        return None  # Dense tables must not be interpreted as two prose columns.
    body = [line for line in lines if height * 0.12 < line[0].bbox[1] < height * 0.94]
    candidates = {
        round((left.bbox[2] + right.bbox[0]) / 2, 1)
        for line in body
        for left, right in pairwise(line)
        if right.bbox[0] - left.bbox[2] >= 12
        and width * 0.25 < (left.bbox[2] + right.bbox[0]) / 2 < width * 0.75
    }
    ranked: list[tuple[int, float, float]] = []
    for x in candidates:
        support = crossings = 0
        for line in body:
            left = [w for w in line if w.bbox[2] <= x]
            right = [w for w in line if w.bbox[0] >= x]
            if not left or not right:
                continue
            gap = min(w.bbox[0] for w in right) - max(w.bbox[2] for w in left)
            if gap >= 12 and not any(w.bbox[0] < x < w.bbox[2] for w in line):
                support += 1
            else:
                crossings += 1
        if support >= 6 and crossings <= support * 0.2:
            ranked.append((support, -abs(x - width / 2), x))
    return max(ranked)[2] if ranked else None


def assemble_page(
    number: int, width: float, height: float, raw: str, words: tuple[Word, ...]
) -> PageLayout:
    """Every input word belongs to exactly one block, including numbers and short headings."""
    lines = _lines(words)
    gutter = _gutter(lines, width, height)
    parts: list[tuple[int | None, list[Word]]] = []
    flags: list[str] = []
    normal_height = median(w.bbox[3] - w.bbox[1] for w in words) if words else 0
    for line in lines:
        is_header = line[0].bbox[1] < height * 0.1 or (
            line[0].bbox[1] < height * 0.2
            and median(w.bbox[3] - w.bbox[1] for w in line) > normal_height * 1.4
        )
        if gutter is None or is_header:
            parts.append((None, line))
            continue
        left = [w for w in line if (w.bbox[0] + w.bbox[2]) / 2 < gutter]
        right = [w for w in line if w not in left]
        crosses = (
            left and right and min(w.bbox[0] for w in right) - max(w.bbox[2] for w in left) < 12
        )
        if crosses or line[0].bbox[1] > height * 0.94:
            parts.append((None, line))
            if crosses and height * 0.18 < line[0].bbox[1] < height * 0.94:
                flags.append("reading_order_requires_review")
        else:
            if left:
                parts.append((0, left))
            if right:
                parts.append((1, right))
    blocks = []
    for index, (column, group) in enumerate(parts):
        kind: Literal["text", "numeric_region", "unknown"] = "text"
        if sum(map(_numeric, group)) >= 3:
            kind = "numeric_region"
        elif not any(c.isalpha() for w in group for c in w.text):
            kind = "unknown"
        blocks.append(
            Block(
                f"b{index:06d}",
                tuple(w.id for w in group),
                " ".join(w.text for w in group),
                _box(group),
                column,
                kind,
            )
        )
    numeric_rows = sum(
        sum(map(_numeric, line)) >= 2 and sum(map(_numeric, line)) / len(line) >= 0.25
        for line in lines
    )
    if sum(b.kind == "numeric_region" for b in blocks) >= 3 or numeric_rows >= 3:
        flags.append("table_or_chart_requires_review")
    if Counter(re.findall(r"\d", raw)) != Counter(
        re.findall(r"\d", " ".join(w.text for w in words))
    ):
        flags.append("numeric_characters_differ_requires_review")
    if not words and raw.strip():
        flags.append("coordinates_missing_requires_review")
    if any(
        w.bbox[0] < 0 or w.bbox[1] < 0 or w.bbox[2] > width + 0.1 or w.bbox[3] > height + 0.1
        for w in words
    ):
        flags.append("coordinates_outside_page_requires_review")
    if gutter is None or "reading_order_requires_review" in flags:
        ordered = sorted(blocks, key=lambda b: (b.bbox[1], b.bbox[0]))
    else:
        first_column_top = min((b.bbox[1] for b in blocks if b.column is not None), default=height)
        ordered = sorted(
            blocks,
            key=lambda b: (
                -1
                if b.column is None and b.bbox[1] < first_column_top
                else (2 if b.column is None else b.column),
                b.bbox[1],
                b.bbox[0],
            ),
        )
    return PageLayout(
        number,
        width,
        height,
        raw,
        words,
        tuple(blocks),
        tuple(b.id for b in ordered),
        gutter,
        tuple(dict.fromkeys(flags)),
    )


def _file_sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def layout_sha256(data: dict) -> str:
    return canonical_sha256({k: v for k, v in data.items() if k != "created_at"})


def validate_layout(data: dict, parent: ValidatedManifest) -> None:
    """Validate provenance, geometry, exact word coverage and an unchanged parent page."""
    _object(
        data,
        {
            "schema_version",
            "source_sha256",
            "parent_result_sha256",
            "searchable_sha256",
            "profile",
            "created_at",
            "review_status",
            "pages",
        },
        "layout",
    )
    _check_strings(data)
    if (
        type(data["schema_version"]) is not int
        or data["schema_version"] != 1
        or data["review_status"] != "unreviewed"
    ):
        raise ManifestError("Неподдерживаемая версия или статус layout.")
    for field in ["source_sha256", "parent_result_sha256", "searchable_sha256"]:
        if not isinstance(data[field], str) or not re.fullmatch(r"[0-9a-f]{64}", data[field]):
            raise ManifestError("Неверный SHA256 layout.")
    if (
        data["source_sha256"] != parent.data["source"]["sha256"]
        or data["parent_result_sha256"] != parent.result_sha256
    ):
        raise ManifestError("Layout относится к другой версии исходного результата.")
    if (
        not isinstance(data["profile"], dict)
        or data["profile"].get("layout_version") != LAYOUT_VERSION
    ):
        raise ManifestError("Неизвестный профиль layout.")
    expected_profile = layout_profile()
    _object(data["profile"], set(expected_profile), "layout.profile")
    for key, expected in expected_profile.items():
        value = data["profile"][key]
        if (
            type(value) is not type(expected)
            or (isinstance(value, str) and not value)
            or (type(value) in (int, float) and (not math.isfinite(value) or value <= 0))
        ):
            raise ManifestError("Неверные параметры профиля layout.")
    if not isinstance(data["created_at"], str):
        raise ManifestError("Неверное время layout.")
    try:
        if datetime.fromisoformat(data["created_at"]).utcoffset() is None:
            raise ValueError
    except ValueError as exc:
        raise ManifestError("Время layout должно включать пояс.") from exc
    if not isinstance(data["pages"], list) or len(data["pages"]) != len(parent.data["pages"]):
        raise ManifestError("Layout должен сохранять все страницы.")
    for page, old in zip(data["pages"], parent.data["pages"], strict=True):
        _object(
            page,
            {
                "page_number",
                "width",
                "height",
                "raw_text",
                "words",
                "blocks",
                "reading_order",
                "gutter",
                "review_flags",
            },
            "layout.pages[]",
        )
        if (
            type(page["page_number"]) is not int
            or page["page_number"] != old["page_number"]
            or page["raw_text"] != old["text"]
        ):
            raise ManifestError("Изменён исходный текст или порядок страниц.")
        for dim in ["width", "height"]:
            if (
                type(page[dim]) not in (int, float)
                or not math.isfinite(page[dim])
                or page[dim] <= 0
            ):
                raise ManifestError("Неверный размер страницы.")
        if page["gutter"] is not None and (
            type(page["gutter"]) not in (int, float) or not 0 < page["gutter"] < page["width"]
        ):
            raise ManifestError("Неверная граница колонок.")
        if not isinstance(page["review_flags"], list) or not all(
            isinstance(f, str) and f for f in page["review_flags"]
        ):
            raise ManifestError("Неверные предупреждения layout.")
        if not isinstance(page["words"], list) or not isinstance(page["blocks"], list):
            raise ManifestError("Нужны списки слов и блоков.")
        words = {}
        for w in page["words"]:
            _object(w, {"id", "text", "bbox"}, "word")
            if (
                not isinstance(w["id"], str)
                or not w["id"]
                or w["id"] in words
                or not isinstance(w["text"], str)
                or not w["text"]
            ):
                raise ManifestError("Повторное слово или неверный текст.")
            _validate_box(w["bbox"])
            words[w["id"]] = w
        block_ids, used = [], []
        for b in page["blocks"]:
            _object(b, {"id", "word_ids", "text", "bbox", "column", "kind"}, "block")
            if (
                not isinstance(b["id"], str)
                or not b["id"]
                or b["id"] in block_ids
                or b["kind"] not in ["text", "numeric_region", "unknown"]
            ):
                raise ManifestError("Неверный блок.")
            if b["column"] is not None and (
                type(b["column"]) is not int or b["column"] not in (0, 1)
            ):
                raise ManifestError("Неверная колонка.")
            _validate_box(b["bbox"])
            ids = b["word_ids"]
            if (
                not isinstance(ids, list)
                or not ids
                or any(not isinstance(i, str) or i not in words for i in ids)
            ):
                raise ManifestError("Блок ссылается на неизвестное слово.")
            if b["text"] != " ".join(words[i]["text"] for i in ids):
                raise ManifestError("Текст блока изменён относительно слов.")
            expected_box = _box([Word(i, words[i]["text"], tuple(words[i]["bbox"])) for i in ids])
            if tuple(b["bbox"]) != expected_box:
                raise ManifestError("Границы блока не соответствуют словам.")
            block_ids.append(b["id"])
            used.extend(ids)
        if (
            sorted(used) != sorted(words)
            or not isinstance(page["reading_order"], list)
            or sorted(page["reading_order"]) != sorted(block_ids)
        ):
            raise ManifestError("Слова или блоки потеряны/повторены.")


def _validate_box(box: list) -> None:
    if (
        not isinstance(box, list)
        or len(box) != 4
        or any(type(v) not in (int, float) or not math.isfinite(v) for v in box)
        or box[0] > box[2]
        or box[1] > box[3]
    ):
        raise ManifestError("Неверные координаты.")


def read_layout(path: Path, parent: ValidatedManifest, searchable: Path) -> dict:
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_invalid_constant,
        )
        validate_layout(data, parent)
        if _file_sha256(searchable) != data["searchable_sha256"]:
            raise ManifestError("SHA256 OCR-PDF не соответствует координатному слою.")
        return data
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        raise ManifestError("Не удалось проверить координатный слой.") from exc


def prepare_layout(bundle: Path, output: Path) -> dict:
    """Write an independent immutable sidecar without OCR or modifying its parent bundle."""
    parent = load_manifest(bundle / "document.json")
    searchable = bundle / "searchable.pdf"
    pages = PdfReader(searchable).pages
    if len(pages) != len(parent.data["pages"]) or any(
        (page.extract_text() or "") != old["text"]
        for page, old in zip(pages, parent.data["pages"], strict=True)
    ):
        raise ManifestError("Текст searchable.pdf не соответствует сырому результату.")
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise ManifestError("Каталог координатного результата уже существует.")
    result = []
    with pdfplumber.open(searchable) as document:
        for page, old in zip(document.pages, parent.data["pages"], strict=True):
            words = tuple(
                Word(
                    f"w{i:06d}",
                    w["text"],
                    tuple(round(float(w[k]), 4) for k in ["x0", "top", "x1", "bottom"]),
                )
                for i, w in enumerate(page.extract_words(x_tolerance=2, y_tolerance=3))
            )
            result.append(
                asdict(
                    assemble_page(
                        old["page_number"],
                        float(page.width),
                        float(page.height),
                        old["text"],
                        words,
                    )
                )
            )
    data = json.loads(
        json.dumps(
            {
                "schema_version": 1,
                "source_sha256": parent.data["source"]["sha256"],
                "parent_result_sha256": parent.result_sha256,
                "searchable_sha256": _file_sha256(searchable),
                "profile": layout_profile(),
                "created_at": datetime.now(UTC).isoformat(),
                "review_status": "unreviewed",
                "pages": result,
            }
        )
    )
    validate_layout(data, parent)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".layout-", dir=output.parent) as tmp:
        staged = Path(tmp) / "layout.json"
        staged.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        output.mkdir()
        try:
            staged.replace(output / "layout.json")
        except BaseException:
            shutil.rmtree(output, ignore_errors=True)
            raise
    return data
