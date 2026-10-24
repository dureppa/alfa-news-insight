"""Conservative explicit period constraints; never infer dates from publication metadata."""

import re

_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_QUARTER = re.compile(r"\b([1-4])\s*[кq]\s*((?:19|20)\d{2}|\d{2})\b", re.I)
_HALF = re.compile(r"\b([12])\s*[пh]\s*((?:19|20)\d{2}|\d{2})\b", re.I)


def period_patterns(query: str) -> tuple[str, ...]:
    """All explicit years/compact quarters/halves must occur in the fragment text.

    Presence is necessary, not proof that the year belongs to the desired forecast.
    Relative dates and prose-only period expressions are deliberately not inferred.
    Patterns are generated from numeric captures, never accepted from the caller.
    Python and PostgreSQL ARE both support the generated lookaround constraints.
    """
    years = {int(m[0]) for m in _YEAR.finditer(query)}
    specific: list[str] = []
    for regex, marker in ((_QUARTER, "кq"), (_HALF, "пh")):
        for match in regex.finditer(query):
            number = int(match[1])
            year = int(match[2])
            if year < 100:
                year += 2000
            years.add(year)
            short = str(year)[2:]
            specific.append(rf"(?<!\w){number}\s*[{marker}]\s*(?:{year}|{short})(?!\w)")
    return tuple(
        rf"(?<!\w)(?:{year}(?!\d)|[1-4]\s*[кq]\s*(?:{year}|{str(year)[2:]})(?!\w)|[12]\s*[пh]\s*(?:{year}|{str(year)[2:]})(?!\w))"
        for year in sorted(years)
    ) + tuple(dict.fromkeys(specific))


def matches_period(query: str, text: str) -> bool:
    return all(re.search(pattern, text, re.I) is not None for pattern in period_patterns(query))
