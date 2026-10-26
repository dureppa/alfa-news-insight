"""Conservative client wording; raw claims and financial conditions stay intact.

Raw drafts, citations and source excerpts remain in their original form.
"""

import re

from agent.product_codes import PRODUCT_CODES

_LABELS = {
    **PRODUCT_CODES,
    "profile_as_of": "дата обновления сведений о компании",
    "revenue_unit": "единицы измерения выручки",
    "revenue_validity": "достоверность данных о выручке",
    "missing_fields": "неизвестные параметры",
}
_KNOWN_CODE = re.compile(r"\b(?:" + "|".join(map(re.escape, _LABELS)) + r")\b")
_FLAG_VALUE = re.compile(
    r"\b(" + "|".join(map(re.escape, PRODUCT_CODES)) + r")\s*:\s*([01](?:\.0+)?)(?!\w|\.\d)"
)
_TECHNICAL_CODE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")
_DIAGNOSTICS = {
    "profile_as_of": "Неизвестно, когда обновлялись сведения о компании.",
    "дата, на которую актуален профиль компании": "Неизвестно, когда обновлялись сведения о компании.",
    "profile_date_unknown": "Неизвестно, когда обновлялись сведения о компании.",
    "дата среза профиля компании": "Неизвестно, когда обновлялись сведения о компании.",
    "дата обновления сведений о компании": "Неизвестно, когда обновлялись сведения о компании.",
    "дата, на которую актуален профиль": "Неизвестно, когда обновлялись сведения о компании.",
    "дата актуальности сведений о продуктах компании": "Неизвестно, когда обновлялись сведения о компании.",
    "дата среза профиля": "Неизвестно, когда обновлялись сведения о компании.",
    "revenue_unit": "Неизвестно, в каких единицах указана выручка.",
    "revenue_validity": "Достоверность данных о выручке не подтверждена.",
    "revenue_not_used": "Выручка не использовалась для оценки влияния.",
}


_PLAIN_PHRASES = {
    "У компании в банковском наборе отмечен": "В данных компании отмечен",
    "По компании в банковских данных отмечен": "В данных компании отмечен",
    "в предоставленном банковском наборе": "в данных",
    "В сведениях компании": "В данных компании",
    "по имеющимся данным не установлено": "не установлено",
    "Действующий договор и его параметры по данным профиля не подтверждены — это только признак продуктовой линейки.": "Наличие и условия действующего договора не подтверждены.",
}
_QUOTES = re.compile('["«»“”]')
_CONDITIONAL_BREAK = re.compile(r";\s+(при|для)(?=\s)", re.IGNORECASE)


def client_analysis_text(text: str) -> str:
    """Translate labels and known verbose phrases, preserving financial conditions."""

    def flag(match: re.Match[str]) -> str:
        meaning = PRODUCT_CODES[match[1]]
        state = "отмечено в данных" if float(match[2]) == 1 else "не отмечено в данных"
        return f"{meaning}: {state}"

    rendered = _KNOWN_CODE.sub(lambda match: _LABELS[match[0]], _FLAG_VALUE.sub(flag, text))
    # Do not edit attributed quotations. These exact wording substitutions never
    # remove negation, modality, dates, quantities or contract conditions.
    if not _QUOTES.search(rendered):
        for verbose, plain in _PLAIN_PHRASES.items():
            rendered = rendered.replace(verbose, plain)
        rendered = _CONDITIONAL_BREAK.sub(lambda match: ". " + match[1].capitalize(), rendered)
    return _TECHNICAL_CODE.sub("параметр компании", rendered)


def client_analysis_block(text: str) -> tuple[str, tuple[str, ...]]:
    """Keep the conclusion intact; relocate only an explicitly historical aside.

    No truncation or inferred summary. An aside with an applicability condition
    stays next to the claim; the complete relocated text goes into limitations.
    """
    rendered = client_analysis_text(text)
    index = rendered.rfind("Для ориентира:")
    if index <= 0:
        return rendered, ()
    main, aside = rendered[:index].rstrip(), rendered[index:].strip()
    normalized = aside.casefold()
    historical = any(
        marker in normalized for marker in ("не текущ", "историческ", "оценка до", "прогноз до")
    )
    conditional = re.search(
        r"\b(?:если|при|только|зависит|неизвестн\w*|договор\w*|контракт\w*|услови\w*|"
        r"применим\w*|не\s+(?:гарантиру|подтвержда|доказыва)\w*)\b",
        normalized,
    )
    if (
        not main.endswith((".", "!", "?"))
        or not aside.endswith((".", "!", "?"))
        or not historical
        or "обзор" not in normalized
        or _QUOTES.search(aside)
        or conditional
    ):
        return rendered, ()
    return main, (aside,)


_INTERNAL_WARNINGS = frozenset(
    {
        "Текст PDF не прошёл ручную проверку.",
        "Фрагмент выделен из текста документа. Ошибки распознавания могут сохраняться.",
        "Автоматическая проверка качества OCR для этой версии отсутствует.",
    }
)


def client_limitations(
    conditions: tuple[str, ...],
    missing: tuple[str, ...],
    warnings: tuple[str, ...],
    *,
    notes: tuple[str, ...] = (),
) -> str | None:
    """Retain all limitations; deduplicate equivalent known diagnostics, never truncate."""

    def item(text: str, *, unknown_parameter: bool = False) -> str:
        stripped = text.strip()
        diagnostic = _DIAGNOSTICS.get(stripped.casefold().rstrip("."))
        if diagnostic is not None:
            return diagnostic
        if _TECHNICAL_CODE.fullmatch(stripped) and stripped not in _LABELS:
            return (
                "Не удалось уточнить один из параметров компании."
                if unknown_parameter
                else "В исходных данных есть предупреждение о качестве, требующее проверки."
            )
        rendered = client_analysis_text(stripped)
        return ("Нет данных: " if unknown_parameter else "") + rendered.rstrip(".") + "."

    lines = [item(condition) for condition in conditions]
    lines.extend(item(field, unknown_parameter=True) for field in missing)
    lines.extend(
        item(warning)
        for message in warnings
        for warning in message.split("; ")
        if warning.strip() not in _INTERNAL_WARNINGS
    )
    lines.extend(item(note) for note in notes)
    # Only formatting/case equivalence is collapsed; negation and numeric values
    # remain part of the key. Unrecognized caveats are kept in full.
    unique: dict[str, str] = {}
    for line in lines:
        key = " ".join(line.casefold().split()).rstrip(".;")
        unique.setdefault(key, line)
    return "\n".join(f"• {line}" for line in unique.values()) or None
