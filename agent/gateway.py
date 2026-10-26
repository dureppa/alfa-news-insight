"""LangChain adapter for the allowed Chat Completions gateway.

One adapter method performs one HTTP request: no repair chains, retries, fallback
hosts, provider-side tools, Responses API or external tracing. Plan and verify stay
non-streaming. Analysis can stream text to an optional observer and still returns
one validated object.
"""

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from time import perf_counter
from types import TracebackType
from typing import Literal, Self
from uuid import UUID, uuid4

import httpx2
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
)
from langchain_openai import ChatOpenAI
from langsmith.run_helpers import tracing_context
from openai import APIStatusError, APITimeoutError, DefaultAsyncHttpxClient, DefaultHttpxClient
from pydantic import ValidationError

from agent import prompts
from agent.contracts import AgentContext, AgentModel, AnalysisDraft, GroundingReport
from agent.debug import DebugEvent, DebugJournal, now_utc
from agent.execution import AnalysisPlan, ReviewResult, RevisionFeedback
from agent.explanation import (
    EXPLANATION_PROMPT,
    EXPLANATION_PROMPT_VERSION,
    ExplanationOutput,
    ExplanationRequest,
)
from agent.generation import CompactAnalysisPlan, InterpretationOutput, ReviewOutput, assemble_draft
from agent.ports import (
    AnalysisProgress,
    ModelBudgetExceededError,
    ModelOutputError,
    ModelTruncatedOutputError,
)
from agent.product_codes import agent_context_payload
from agent.settings import GatewaySettings
from agent.usage import CallUsage as CallUsage
from agent.usage import UsageJournal

logger = logging.getLogger(__name__)


class LangChainGatewayModel:
    def __init__(
        self,
        settings: GatewaySettings,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        on_usage: Callable[[CallUsage], None] | None = None,
        bank_search_available: bool = True,
        analysis_progress: AnalysisProgress | None = None,
    ) -> None:
        self.usage_journal = UsageJournal(settings.usage_dir)
        self.debug_journal = (
            DebugJournal(
                settings.usage_dir.parent / "debug", self.usage_journal.run_id, settings.api_key
            )
            if settings.debug_llm
            else None
        )
        self._bank_search_available = bank_search_available
        self._settings = settings
        self._on_usage = on_usage
        self._progress = analysis_progress
        self._http = DefaultHttpxClient(follow_redirects=False)
        self._async_http = DefaultAsyncHttpxClient(follow_redirects=False, transport=transport)
        self._chat = ChatOpenAI(
            model_name=settings.model,
            openai_api_key=settings.api_key,
            openai_api_base=settings.base_url,
            request_timeout=settings.timeout_seconds,
            max_retries=0,
            use_responses_api=False,
            stream_usage=False,
            cache=False,
            n=1,
            http_client=self._http,
            http_async_client=self._async_http,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        try:
            await self._async_http.aclose()
        finally:
            self._http.close()

    async def plan(self, context: AgentContext) -> AnalysisPlan:
        generated = await self._structured(
            "PLAN", prompts.PLAN, CompactAnalysisPlan, agent_context_payload(context)
        )
        return AnalysisPlan.model_validate(generated.model_dump())

    async def analyze(
        self,
        context: AgentContext,
        plan: AnalysisPlan,
        *,
        previous_draft: AnalysisDraft | None,
        feedback: RevisionFeedback | None,
    ) -> AnalysisDraft:
        on_text = None
        if self._progress is not None:
            await self._progress.begin_analysis()
            on_text = self._progress.accept_text
        generated = await self._structured(
            "ANALYZE",
            prompts.ANALYZE,
            InterpretationOutput,
            {
                **agent_context_payload(context),
                "plan": plan.model_dump(mode="json"),
                "previous_draft": previous_draft.model_dump(mode="json")
                if previous_draft
                else None,
                "feedback": feedback.model_dump(mode="json") if feedback else None,
            },
            on_text=on_text,
        )
        try:
            draft = assemble_draft(context, plan, generated)
        except ValueError:
            raise ModelOutputError("The model selected invalid draft evidence") from None
        if self._progress is not None:
            await self._progress.accept_draft(context, draft)
        return draft

    async def verify(
        self,
        context: AgentContext,
        draft: AnalysisDraft,
        grounding: GroundingReport,
        *,
        retry_after_truncation: bool = False,
    ) -> ReviewResult:
        if self._progress is not None:
            await self._progress.begin_verification()
        generated = await self._structured(
            "VERIFY",
            prompts.VERIFY_RECOVERY if retry_after_truncation else prompts.VERIFY,
            ReviewOutput,
            {
                **agent_context_payload(context),
                "draft": draft.model_dump(mode="json"),
                "grounding": {**grounding.model_dump(mode="json"), "passed": grounding.passed},
            },
        )

        try:
            return generated.assemble()
        except ValueError:
            raise ModelOutputError("The model returned an invalid review action/fetch") from None

    async def explain(self, request: ExplanationRequest) -> ExplanationOutput:
        """One request, no plan, retrieval, correction or semantic verifier."""
        return await self.generate_structured(
            "EXPLAIN",
            EXPLANATION_PROMPT,
            ExplanationOutput,
            request.model_dump(mode="json"),
            prompt_version=EXPLANATION_PROMPT_VERSION,
        )

    async def check_api(self) -> CallUsage:
        """One small paid connectivity check; no company/document data is sent."""
        _, usage, _ = await self._invoke(
            "CHECK_API", "Ответь одним словом OK.", "Проверка подключения.", max_output_tokens=64
        )
        return usage

    async def _structured[T: AgentModel](
        self,
        stage: Literal["PLAN", "ANALYZE", "VERIFY"],
        instruction: str,
        schema: type[T],
        data: dict[str, object],
        *,
        on_text: Callable[[str], Awaitable[None]] | None = None,
    ) -> T:
        capabilities = ""
        if not self._bank_search_available:
            capabilities = (
                "\nВ этом запуске поиск банковских материалов НЕ подключён. "
                "Не запрашивай query или refine_search для нового поиска. "
                "Можно открыть только fragment_ids из context.bank_materials. "
                "Отсутствие позиции банка допустимо; оцени достаточность имеющихся оснований."
            )
        return await self.generate_structured(
            stage,
            prompts.COMMON + "\n" + instruction + capabilities,
            schema,
            data,
            prompt_version=prompts.PROMPT_VERSION,
            max_output_tokens={
                "PLAN": self._settings.plan_max_output_tokens,
                "VERIFY": self._settings.verify_max_output_tokens,
            }.get(stage),
            on_text=on_text,
        )

    async def generate_structured[T: AgentModel](
        self,
        stage: Literal["PLAN", "ANALYZE", "VERIFY", "EXTRACT", "EXPLAIN"],
        instruction: str,
        schema: type[T],
        data: dict[str, object],
        *,
        prompt_version: str,
        max_output_tokens: int | None = None,
        on_text: Callable[[str], Awaitable[None]] | None = None,
    ) -> T:
        """One validated request over the same allowed gateway and usage journal."""
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        response, _, call_id = await self._invoke(
            stage,
            instruction + "\nJSON Schema:\n" + schema_json,
            json.dumps(data, ensure_ascii=False),
            max_output_tokens=max_output_tokens or self._settings.max_output_tokens,
            prompt_version=prompt_version,
            structured_json=self._settings.json_mode and stage != "EXTRACT",
            on_text=on_text,
        )
        text = str(response.text).strip()
        fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", text, flags=re.DOTALL)
        if fenced:
            text = fenced.group(1)
        issues: tuple[str, ...]
        try:
            parsed: object = json.loads(
                text, object_pairs_hook=_unique_object, parse_constant=_reject_constant
            )
            return schema.model_validate(parsed)
        except json.JSONDecodeError as error:
            error_type = "json_syntax"
            issues = (f"line:{error.lineno}:column:{error.colno}",)
        except ValidationError as error:
            error_type = "schema_validation"
            # Field names/types only: never log rejected values or arbitrary extra keys.
            issues = tuple(
                f"{item['loc'][0] if item['loc'] and item['loc'][0] in schema.model_fields else '$'}:{item['type']}"
                for item in error.errors(include_input=False, include_url=False)[:8]
            )
        except ValueError:
            error_type, issues = "json_structure", ()
        await self._debug(
            stage,
            call_id,
            "invalid_response",
            error_type=error_type,
            validation_issues=issues,
            prompt_version=prompt_version,
        )
        logger.info(
            "[%s] invalid_response type=%s issues=%s call=%s", stage, error_type, issues, call_id
        )
        raise ModelOutputError(f"Structured response failed: {error_type}") from None

    async def _invoke(
        self,
        stage: Literal["PLAN", "ANALYZE", "VERIFY", "CHECK_API", "EXTRACT", "EXPLAIN"],
        system: str,
        data: str,
        *,
        max_output_tokens: int,
        prompt_version: str = prompts.PROMPT_VERSION,
        structured_json: bool = False,
        on_text: Callable[[str], Awaitable[None]] | None = None,
    ) -> tuple[AIMessage, CallUsage, UUID]:
        call_id = uuid4()
        started = perf_counter()
        await self._debug(
            stage,
            call_id,
            "request",
            system=system,
            data=data,
            max_tokens=max_output_tokens,
            prompt_version=prompt_version,
        )
        logger.info(
            "[%s] request model=%s max_tokens=%d call=%s",
            stage,
            self._settings.model,
            max_output_tokens,
            call_id,
        )
        try:
            # Explicitly suppress tracing even if the host has LangSmith enabled.
            with tracing_context(enabled=False):
                messages = [SystemMessage(content=system), HumanMessage(content=data)]
                # Preserve the widely supported Chat Completions max_tokens
                # spelling; ChatOpenAI otherwise renames its constructor arg.
                extra_body: dict[str, object] = {
                    "max_tokens": max_output_tokens,
                    **({"response_format": {"type": "json_object"}} if structured_json else {}),
                }
                if on_text is None:
                    response = await self._chat.ainvoke(
                        messages,
                        config={"callbacks": []},
                        extra_body=extra_body,
                    )
                else:
                    response = await self._read_stream(messages, on_text, extra_body=extra_body)
        except APITimeoutError:
            await self._debug(
                stage, call_id, "error", error_type="timeout", prompt_version=prompt_version
            )
            logger.info("[%s] error timeout call=%s", stage, call_id)
            raise TimeoutError("The gateway request timed out") from None
        except APIStatusError as error:
            await self._debug(
                stage,
                call_id,
                "error",
                error_type=f"http_{error.status_code}",
                prompt_version=prompt_version,
            )
            logger.info("[%s] error HTTP %d call=%s", stage, error.status_code, call_id)
            if "budget has been exceeded" in str(error.body).casefold():
                raise ModelBudgetExceededError("The shared gateway budget is exhausted") from None
            raise
        except (Exception, asyncio.CancelledError) as error:
            await self._debug(
                stage,
                call_id,
                "error",
                error_type=type(error).__name__,
                prompt_version=prompt_version,
            )
            logger.info("[%s] error %s call=%s", stage, type(error).__name__, call_id)
            raise
        metadata = response.usage_metadata
        usage = CallUsage(
            stage=stage,
            prompt_version=prompt_version,
            model=self._settings.model,
            input_tokens=metadata["input_tokens"] if metadata else None,
            output_tokens=metadata["output_tokens"] if metadata else None,
            total_tokens=metadata["total_tokens"] if metadata else None,
        )
        finish_reason = response.response_metadata.get("finish_reason")
        # Save before format validation or callbacks: rejected output still costs tokens.
        await self.usage_journal.append(
            usage,
            finish_reason=finish_reason if isinstance(finish_reason, str) else None,
            call_id=call_id,
        )
        elapsed_ms = round((perf_counter() - started) * 1000)
        await self._debug(
            stage,
            call_id,
            "response",
            response=response,
            usage=usage,
            elapsed_ms=elapsed_ms,
            prompt_version=prompt_version,
        )
        logger.info(
            "[%s] response finish=%s tokens=%s elapsed_ms=%d call=%s",
            stage,
            finish_reason,
            usage.total_tokens,
            elapsed_ms,
            call_id,
        )
        if self._on_usage is not None:
            self._on_usage(usage)
        if finish_reason not in {None, "stop"} or not str(response.text).strip():
            await self._debug(
                stage,
                call_id,
                "invalid_response",
                error_type="truncated_output"
                if finish_reason == "length"
                else ("empty_output" if not str(response.text).strip() else "nonstop_output"),
                prompt_version=prompt_version,
            )
            logger.info(
                "[%s] invalid_response finish=%s empty=%s call=%s",
                stage,
                finish_reason,
                not str(response.text).strip(),
                call_id,
            )
            if finish_reason == "length":
                raise ModelTruncatedOutputError("The provider truncated the model response")
            raise ModelOutputError("The model response was empty or refused")
        return response, usage, call_id

    async def _read_stream(
        self,
        messages: list[BaseMessage],
        on_text: Callable[[str], Awaitable[None]],
        *,
        extra_body: dict[str, object],
    ) -> AIMessage:
        """Read analysis tokens. The caller still validates the finished text."""
        collected: list[str] = []
        combined: AIMessageChunk | None = None
        async for chunk in self._chat.astream(
            messages,
            config={"callbacks": []},
            extra_body=extra_body,
            stream_usage=True,
        ):
            if not isinstance(chunk, AIMessageChunk):
                raise ModelOutputError("Expected an AI message chunk")
            combined = chunk if combined is None else combined + chunk
            piece = chunk.content if isinstance(chunk.content, str) else ""
            if piece:
                collected.append(piece)
                await on_text("".join(collected))
        if combined is None:
            return AIMessage(content="")
        return combined

    async def _debug(
        self,
        stage: Literal["PLAN", "ANALYZE", "VERIFY", "CHECK_API", "EXTRACT", "EXPLAIN"],
        call_id: UUID,
        event: Literal["request", "response", "error", "invalid_response"],
        *,
        prompt_version: str = prompts.PROMPT_VERSION,
        system: str | None = None,
        data: str | None = None,
        max_tokens: int | None = None,
        response: AIMessage | None = None,
        usage: CallUsage | None = None,
        elapsed_ms: int | None = None,
        error_type: str | None = None,
        validation_issues: tuple[str, ...] = (),
    ) -> None:
        if self.debug_journal is None:
            return
        finish = response.response_metadata.get("finish_reason") if response else None
        await self.debug_journal.append(
            DebugEvent(
                run_id=self.usage_journal.run_id,
                call_id=call_id,
                recorded_at=now_utc(),
                stage=stage,
                event=event,
                prompt_version=prompt_version,
                model=self._settings.model,
                system_text=system,
                data_text=data,
                max_output_tokens=max_tokens,
                response_text=str(response.text) if response else None,
                finish_reason=finish if isinstance(finish, str) else None,
                usage=usage,
                elapsed_ms=elapsed_ms,
                error_type=error_type,
                validation_issues=validation_issues,
            )
        )


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Nonstandard JSON constant")
