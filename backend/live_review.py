"""Разбор одной карточки в момент, когда её открывают.

Статьи готовит независимый worker. Здесь та же функция
`review_event` сообщает готовые куски текста, не меняя шаги агента.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from typing import Literal

from agent.contracts import AgentContext, AnalysisDraft
from agent.failures import model_failure_code
from agent.verification import verify_grounding
from backend.agent_checks import hypothesis_checks
from backend.agent_copy import client_analysis_block, client_limitations
from backend.agent_errors import model_failure_message
from backend.agent_insights import insight_for, published_insights
from backend.feed import as_role, catalog_item, recommendation_item
from backend.live_prepare import review_event, saved_semantic_outcome
from backend.models import AnalysisUnavailableEvent, Insight
from backend.partial_json import completed_top_level_strings
from backend.stubs import get_insight

logger = logging.getLogger(__name__)

_RESET_IDS = ("whyCompany", "impact", "bankPosition", "checkNext", "limitations")
_TEXT_FIELDS = {"mechanism": "impact", "text": "whyCompany"}
_DRAFT_IDS = ("whyCompany", "impact", "bankPosition", "checkNext", "limitations")
_runs: dict[str, "LiveBuffer"] = {}
_guard = asyncio.Lock()


class LiveBuffer:
    """События одного разбора. Поздний подписчик читает их с начала."""

    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []
        self.done = False
        self._cond = asyncio.Condition()

    async def add(self, event: dict[str, object]) -> None:
        async with self._cond:
            self.events.append(event)
            if event.get("type") in {"ready", "unavailable", "error"}:
                self.done = True
            self._cond.notify_all()

    async def follow(self) -> AsyncIterator[dict[str, object] | None]:
        index = 0
        while True:
            async with self._cond:
                while index >= len(self.events) and not self.done:
                    try:
                        await asyncio.wait_for(self._cond.wait(), 15)
                    except TimeoutError:
                        break
                if index < len(self.events):
                    event: dict[str, object] | None = self.events[index]
                    index += 1
                elif self.done:
                    return
                else:
                    event = None
            yield event
            if event is not None and event.get("type") in {"ready", "unavailable", "error"}:
                return


class ReviewProgress:
    """Показывает ячейку, когда её текст в анкете уже закрыт."""

    def __init__(self, buffer: LiveBuffer) -> None:
        self.buffer = buffer
        self.emitted: set[str] = set()

    async def begin_analysis(self) -> None:
        if self.emitted:
            await self.buffer.add({"type": "reset", "ids": list(_RESET_IDS)})
        self.emitted.clear()
        await self.buffer.add({"type": "phase", "phase": "analyzing"})

    async def begin_verification(self) -> None:
        await self.buffer.add({"type": "phase", "phase": "verifying"})

    async def accept_text(self, accumulated: str) -> None:
        fields = completed_top_level_strings(accumulated)
        for key, value in fields.items():
            section_id = _TEXT_FIELDS.get(key)
            if section_id is None or section_id in self.emitted:
                continue
            self.emitted.add(section_id)
            await self.buffer.add(
                {"type": "section", "id": section_id, "body": client_analysis_block(value)[0]}
            )

    async def accept_draft(self, context: AgentContext, draft: AnalysisDraft) -> None:
        sections = sections_from_draft(context, draft)
        for section_id in _DRAFT_IDS:
            if section_id in self.emitted and section_id in _TEXT_FIELDS.values():
                continue
            self.emitted.add(section_id)
            await self.buffer.add(
                {"type": "section", "id": section_id, "body": sections[section_id]}
            )


def sections_from_draft(context: AgentContext, draft: AnalysisDraft) -> dict[str, str | None]:
    """Те же подписи, что у готовой карточки, пока проверка ещё не сохранила разбор."""
    interpretation = next(
        (claim.text for claim in draft.claims if claim.kind == "interpretation"), None
    )
    bank = [claim.text for claim in draft.claims if claim.kind == "bank_position"]
    mechanism, mechanism_notes = client_analysis_block(
        "\n\n".join(hypothesis.mechanism for hypothesis in draft.hypotheses)
    )
    interpretation, interpretation_notes = (
        client_analysis_block(interpretation) if interpretation else (None, ())
    )
    warnings = tuple(
        dict.fromkeys(issue.message for issue in verify_grounding(context, draft).warnings)
    )
    missing = tuple(
        dict.fromkeys(
            field for hypothesis in draft.hypotheses for field in hypothesis.missing_company_fields
        )
    )
    conditions = tuple(
        dict.fromkeys(
            condition for hypothesis in draft.hypotheses for condition in hypothesis.conditions
        )
    )
    return {
        "whyCompany": interpretation,
        "impact": mechanism or None,
        "bankPosition": "\n\n".join(bank) if bank else None,
        "checkNext": hypothesis_checks(draft.hypotheses),
        "limitations": client_limitations(
            conditions, missing, warnings, notes=(*interpretation_notes, *mechanism_notes)
        ),
    }


def analysis_pending(company_id: str | None, role_id: str, insight_id: str, direction: str) -> bool:
    return analysis_status(company_id, role_id, insight_id, direction) == "pending"


def analysis_status(
    company_id: str | None, role_id: str, insight_id: str, direction: str
) -> Literal["ready", "pending", "preview", "insufficient_data", "not_relevant"]:
    if get_insight(insight_id, direction) is not None:
        return "ready"
    completed = any(
        insight_id in (item.insight.id, item.event_id, item.news_source_id)
        for item in published_insights(company_id, role_id)
    )
    if completed:
        return "ready"
    outcome = saved_semantic_outcome(company_id, insight_id, role_id)
    if outcome is not None:
        return outcome
    return "pending" if insight_for(company_id, role_id, insight_id) is not None else "preview"


async def iter_card_review(
    company_id: str | None,
    role_id: str,
    insight_id: str,
    direction_name: str,
    *,
    shared: bool = False,
    manual: bool = False,
) -> AsyncIterator[dict[str, object] | None]:
    demo = get_insight(insight_id, direction_name)
    if demo is not None:
        yield _ready(demo)
        return
    published = await asyncio.to_thread(published_insights, company_id, role_id)
    for item in published:
        if insight_id in (item.insight.id, item.event_id, item.news_source_id):
            yield _ready(item.insight)
            return
    recommendation = (
        await asyncio.to_thread(catalog_item, insight_id, company_id)
        if shared or manual
        else await asyncio.to_thread(recommendation_item, company_id, role_id, insight_id)
    )
    if recommendation is None:
        yield {"type": "error", "message": "Такой карточки нет."}
        return
    happened = next(
        (section.body for section in recommendation.sections if section.id == "whatHappened"),
        None,
    )
    if manual:
        buffer = await _start_review(company_id or "", role_id, insight_id, happened, manual=True)
    else:
        buffer = await _start_review(company_id or "", role_id, insight_id, happened, shared=shared)
    async for event in buffer.follow():
        yield event


def _ready(insight: Insight) -> dict[str, object]:
    return {"type": "ready", "insight": insight.model_dump(mode="json", by_alias=True)}


async def _start_review(
    company_id: str,
    role_id: str,
    event_id: str,
    what_happened: str | None,
    *,
    shared: bool = False,
    manual: bool = False,
) -> LiveBuffer:
    key = f"{company_id}:{role_id}:{event_id}"
    async with _guard:
        current = _runs.get(key)
        if current is not None:
            return current
        buffer = LiveBuffer()
        _runs[key] = buffer
        work = (
            _produce(key, buffer, company_id, role_id, event_id, what_happened, manual=True)
            if manual
            else _produce(key, buffer, company_id, role_id, event_id, what_happened, shared=True)
            if shared
            else _produce(key, buffer, company_id, role_id, event_id, what_happened)
        )
        task = asyncio.create_task(work)
        task.add_done_callback(_discard)
        return buffer


def _discard(task: asyncio.Task[None]) -> None:
    if task.cancelled() or task.exception() is None:
        return
    logger.warning("card_review_task_failed error=%s", type(task.exception()).__name__)


async def _produce(
    key: str,
    buffer: LiveBuffer,
    company_id: str,
    role_id: str,
    event_id: str,
    what_happened: str | None,
    *,
    shared: bool = False,
    manual: bool = False,
) -> None:
    try:
        await buffer.add({"type": "phase", "phase": "preparing"})
        await buffer.add({"type": "section", "id": "whatHappened", "body": what_happened})
        role = as_role(role_id)
        if role is None or not company_id:
            await buffer.add({"type": "error", "message": "Разбор сейчас недоступен."})
            return
        result = (
            await review_event(company_id, role, event_id, ReviewProgress(buffer), manual=True)
            if manual
            else await review_event(company_id, role, event_id, ReviewProgress(buffer), shared=True)
            if shared
            else await review_event(company_id, role, event_id, ReviewProgress(buffer))
        )
        status = result.status if result is not None else None
        if status == "insufficient_data" or status == "not_relevant":
            outcome = AnalysisUnavailableEvent(status=status)
            await buffer.add(outcome.model_dump(mode="json"))
            return
        if result is not None and result.status == "failed":
            message = model_failure_message(result.error.code if result.error else None)
            await buffer.add({"type": "error", "message": message or "Разбор не загрузился."})
            return
        loaded = await asyncio.to_thread(insight_for, company_id, role_id, event_id)
        if loaded is None or loaded.id == event_id:
            await buffer.add({"type": "error", "message": "Разбор не загрузился."})
            return
        await buffer.add(_ready(loaded))
    except asyncio.CancelledError:
        raise
    except Exception as error:
        logger.warning("card_review_failed event=%s error=%s", event_id, type(error).__name__)
        await buffer.add({"type": "error", "message": _public_error(error)})
    finally:
        async with _guard:
            if _runs.get(key) is buffer:
                _runs.pop(key, None)


def _public_error(error: Exception) -> str:
    if message := model_failure_message(model_failure_code(error)):
        return message
    if isinstance(error, RuntimeError) and str(error) == "review_unconfigured":
        return "Разбор сейчас недоступен."
    if isinstance(error, ValueError):
        return "Для этой новости разбор не собрался."
    return "Разбор не загрузился."
