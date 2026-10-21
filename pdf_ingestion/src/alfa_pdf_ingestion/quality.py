"""Conservative OCR warnings. Never repair text or approve a document."""

import re
from typing import Literal

from alfa_pdf_ingestion.models import PageText, QualityIssue, QualityReport

RULESET_VERSION = "0.1.0"

# Patterns are compiled once; context stays within one physical text line.
_FINANCIAL_CONTEXT = re.compile(
    r"\b(?:преми\w*|спред\w*|купон\w*|доходност\w*|базис\w*|ОФЗ|"
    r"premium|spread|coupon|yield|OFZ)\b",
    re.IGNORECASE,
)
_SUSPICIOUS_SUFFIX = re.compile(r"(?<!\w)\d+(?:[.,]\d+)?(?:6[nп]|бn)(?!\w)", re.IGNORECASE)
_VALUE = r"\d+(?:[.,]\d+)?(?:[^\S\r\n]*[-–—][^\S\r\n]*\d+(?:[.,]\d+)?)?"
_BASIS_POINTS = re.compile(
    rf"(?<!\w){_VALUE}[^\S\r\n]+(?P<unit>[б6][^\S\r\n]*\.[^\S\r\n]*[пn]\.?)"
    r"(?!\w)",
    re.IGNORECASE,
)
_RUBLE = re.compile(r"(?<!\w)[рp][уy][б6b](?!\w)", re.IGNORECASE)
_AMOUNT_BEFORE = re.compile(r"(?:\d[\d\s.,]*|(?:млрд|млн|тыс)\.?)\s*$", re.IGNORECASE)
_YEAR = re.compile(r"(?<!\w)(?:19|20)\d{2}(?!\w)")
_PERIOD_TOKEN = r"(?:1|10|11)(?:19|20)\d{2}"
_PERIOD = re.compile(rf"(?<!\w){_PERIOD_TOKEN}(?!\w)")
_HEADER_PREFIX = re.compile(r"^\s*(?:годы?|периоды?)\s*:?\s*", re.IGNORECASE)
_HEADER_TOKEN = re.compile(
    rf"(?:(?:19|20)\d{{2}}|[12][ПHН](?:(?:19|20)\d{{2}})?|{_PERIOD_TOKEN})",
    re.IGNORECASE,
)
_NUMBER = r"[+-]?\d+(?:[.,]\d+)?(?:%|[xх])?"
_MISSING = r"(?:N\s*/\s*A|[МM]\s*/\s*[АA])"
_CELL = rf"(?:{_NUMBER}|{_MISSING})"
_CELL_TOKEN = re.compile(rf"(?<!\w){_CELL}(?!\w)", re.IGNORECASE)
_NUMBER_TOKEN = re.compile(_NUMBER, re.IGNORECASE)
_NUMERIC_ROW = re.compile(rf"{_CELL}(?:[\s|;]+{_CELL})*[\s|;]*", re.IGNORECASE)
_BAD_MISSING = re.compile(r"(?<!\w)[МM]\s*/\s*[АA](?!\w)", re.IGNORECASE)


def _is_year_header(line: str) -> bool:
    if len(_YEAR.findall(line)) < 2:
        return False
    header = _HEADER_PREFIX.sub("", line, count=1)
    tokens = re.split(r"[\s|;,]+", header.strip())
    return bool(tokens) and all(_HEADER_TOKEN.fullmatch(token) for token in tokens)


def _is_numeric_row(line: str) -> bool:
    first = _CELL_TOKEN.search(line)
    if first is None:
        return False
    tail = line[first.start() :]
    if _NUMERIC_ROW.fullmatch(tail) is None:
        return False
    return (
        sum(
            _NUMBER_TOKEN.fullmatch(token.group()) is not None
            for token in _CELL_TOKEN.finditer(tail)
        )
        >= 2
    )


def check_quality(pages: list[PageText]) -> QualityReport:
    """Return versioned warnings with original Python character offsets.

    Absence of warnings is not a quality guarantee. A warning is not a correction.
    """
    issues = []
    for page in pages:
        page_issues = []
        offset = 0
        for raw_line in page.text.splitlines(keepends=True):
            line = raw_line.rstrip("\r\n")

            def add(
                rule_id: str,
                category: Literal["number", "unit", "period"],
                span: tuple[int, int],
                message: str,
                *,
                page_issues: list[QualityIssue] = page_issues,
                page_number: int = page.page_number,
                offset: int = offset,
                line: str = line,
            ) -> None:
                start, end = span
                page_issues.append(
                    QualityIssue(
                        rule_id=rule_id,
                        category=category,
                        page_number=page_number,
                        start=offset + start,
                        end=offset + end,
                        text=line[start:end],
                        message=message,
                    )
                )

            financial_line = _FINANCIAL_CONTEXT.search(line) is not None
            if financial_line:
                for match in _SUSPICIOUS_SUFFIX.finditer(line):
                    add(
                        "suspicious_number_suffix",
                        "number",
                        match.span(),
                        "Необычный суффикс числа в финансовом контексте. "
                        "Проверьте значение и единицу по оригиналу.",
                    )
            if financial_line or "%" in line:
                for match in _BASIS_POINTS.finditer(line):
                    unit = re.sub(r"\s+", "", match.group("unit")).casefold()
                    if unit not in {"б.п", "б.п."}:
                        add(
                            "suspicious_basis_points_unit",
                            "unit",
                            match.span("unit"),
                            "Подозрительное обозначение единицы после числа. "
                            "Проверьте базисные пункты по оригиналу.",
                        )

            for match in _RUBLE.finditer(line):
                if match.group().casefold() == "руб":
                    continue
                prefix = line[max(0, match.start() - 48) : match.start()]
                if _AMOUNT_BEFORE.search(prefix):
                    add(
                        "suspicious_currency_unit",
                        "unit",
                        match.span(),
                        "Необычная запись валютной единицы рядом с суммой или масштабом. "
                        "Проверьте единицу по оригиналу.",
                    )

            if _is_year_header(line):
                for match in _PERIOD.finditer(line):
                    add(
                        "suspicious_period_header",
                        "period",
                        match.span(),
                        "Неоднозначный токен в строке периодов. "
                        "Проверьте год и обозначение полугодия по оригиналу.",
                    )

            if _BAD_MISSING.search(line) and _is_numeric_row(line):
                for match in _BAD_MISSING.finditer(line):
                    add(
                        "suspicious_missing_value_marker",
                        "number",
                        match.span(),
                        "Необычный маркер в числовой строке. "
                        "Проверьте, обозначает ли он отсутствующее значение.",
                    )
            offset += len(raw_line)

        page_issues.sort(key=lambda issue: (issue.start, issue.rule_id))
        issues.extend(page_issues)
    return QualityReport(ruleset_version=RULESET_VERSION, issues=issues)
