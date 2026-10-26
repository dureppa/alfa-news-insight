"""Public chat wording; do not echo internal identifiers or readiness flags."""

import re

from backend.agent_copy import client_analysis_text
from backend.models import ChatTurn

_READY_FLAG = re.compile(r"\banalysis_ready\s*[=:]\s*(true|false)\b", re.IGNORECASE)
_INTERNAL_WORD = re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b")
# Never release part of a field/value while an SSE chunk is still arriving.
_PROTECTED = re.compile(
    r"\banalysis_ready(?:\s*[=:]\s*[A-Za-z]*)?"
    r"|\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+(?:\s*:\s*[01](?:\.\d*)?)?",
    re.IGNORECASE,
)


def public_chat_text(text: str) -> str:
    rendered = _READY_FLAG.sub(
        lambda m: "персональный разбор подготовлен"
        if m[1].lower() == "true"
        else "проверенного персонального вывода пока нет",
        text,
    )
    return _INTERNAL_WORD.sub("служебный параметр", client_analysis_text(rendered))


def public_chat_prefix(text: str) -> str:
    """Release ordinary prose immediately; hold unfinished ASCII fields and values."""
    cut = len(text)
    token = re.search(r"[A-Za-z][A-Za-z0-9_:.=]*$", text)
    if token:
        cut = token.start()
    for match in _PROTECTED.finditer(text):
        if len(text) - match.end() < 8 or match.start() < cut < match.end():
            cut = min(cut, match.start())
    return public_chat_text(text[:cut])


def public_chat_turn(turn: ChatTurn) -> ChatTurn:
    """Project historical answers without rewriting the stored audit record."""
    return turn.model_copy(
        update={
            "answer": public_chat_text(turn.answer),
            "evidence": tuple(
                item
                for item in turn.evidence
                if item.label not in {"Сведения о компании", "Профиль компании"}
            ),
        }
    )
