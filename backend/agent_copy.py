"""Client labels for diagnostics, without summarizing or changing financial claims.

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
    "revenue_unit": "Неизвестно, в каких единицах указана выручка.",
    "revenue_validity": "Достоверность данных о выручке не подтверждена.",
    "revenue_not_used": "Выручка не использовалась для оценки влияния.",
}


def client_analysis_text(text: str) -> str:
    """Translate only known labels/boolean flags, preserving numbers and conditions."""

    def flag(match: re.Match[str]) -> str:
        meaning = PRODUCT_CODES[match[1]]
        state = "отмечено в данных" if float(match[2]) == 1 else "не отмечено в данных"
        return f"{meaning}: {state}"

    return _KNOWN_CODE.sub(lambda match: _LABELS[match[0]], _FLAG_VALUE.sub(flag, text))


_INTERNAL_WARNINGS = frozenset(
    {
        "Текст PDF не прошёл ручную проверку.",
        "Фрагмент выделен из текста документа. Ошибки распознавания могут сохраняться.",
        "Автоматическая проверка качества OCR для этой версии отсутствует.",
    }
)


def client_limitations(
    conditions: tuple[str, ...], missing: tuple[str, ...], warnings: tuple[str, ...]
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
    return "\n".join(f"• {line}" for line in dict.fromkeys(lines)) or None
