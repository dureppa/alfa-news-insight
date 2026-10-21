"""LangChain adapter for the allowed Chat Completions gateway.

One adapter method performs one HTTP request: no repair chains, retries, fallback
hosts, provider-side tools, Responses API, streaming or external tracing.
"""

import json
import re
from collections.abc import Callable
from types import TracebackType
from typing import Literal, Self

import httpx2
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from langsmith.run_helpers import tracing_context
from openai import APIStatusError, APITimeoutError, DefaultAsyncHttpxClient, DefaultHttpxClient

from agent import prompts
from agent.contracts import AgentContext, AgentModel, AnalysisDraft, GroundingReport
from agent.execution import AnalysisPlan, ReviewResult, RevisionFeedback
from agent.ports import ModelBudgetExceededError, ModelOutputError
from agent.settings import GatewaySettings
from agent.usage import CallUsage as CallUsage
from agent.usage import UsageJournal


class LangChainGatewayModel:
    def __init__(
        self,
        settings: GatewaySettings,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        on_usage: Callable[[CallUsage], None] | None = None,
        bank_search_available: bool = True,
    ) -> None:
        self.usage_journal = UsageJournal(settings.usage_dir)
        self._bank_search_available = bank_search_available
        self._settings = settings
        self._on_usage = on_usage
        self._http = DefaultHttpxClient(follow_redirects=False)
        self._async_http = DefaultAsyncHttpxClient(follow_redirects=False, transport=transport)
        self._chat = ChatOpenAI(
            model_name=settings.model,
            openai_api_key=settings.api_key,
            openai_api_base=settings.base_url,
            request_timeout=settings.timeout_seconds,
            max_retries=0,
            use_responses_api=False,
            streaming=False,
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
        return await self._structured(
            "PLAN", prompts.PLAN, AnalysisPlan, {"context": context.model_dump(mode="json")}
        )

    async def analyze(
        self,
        context: AgentContext,
        plan: AnalysisPlan,
        *,
        previous_draft: AnalysisDraft | None,
        feedback: RevisionFeedback | None,
    ) -> AnalysisDraft:
        return await self._structured(
            "ANALYZE",
            prompts.ANALYZE,
            AnalysisDraft,
            {
                "context": context.model_dump(mode="json"),
                "plan": plan.model_dump(mode="json"),
                "previous_draft": previous_draft.model_dump(mode="json")
                if previous_draft
                else None,
                "feedback": feedback.model_dump(mode="json") if feedback else None,
            },
        )

    async def verify(
        self, context: AgentContext, draft: AnalysisDraft, grounding: GroundingReport
    ) -> ReviewResult:
        return await self._structured(
            "VERIFY",
            prompts.VERIFY,
            ReviewResult,
            {
                "context": context.model_dump(mode="json"),
                "draft": draft.model_dump(mode="json"),
                "grounding": {**grounding.model_dump(mode="json"), "passed": grounding.passed},
            },
        )

    async def check_api(self) -> CallUsage:
        """One small paid connectivity check; no company/document data is sent."""
        _, usage = await self._invoke(
            "CHECK_API", "Ответь одним словом OK.", "Проверка подключения.", max_output_tokens=64
        )
        return usage

    async def _structured[T: AgentModel](
        self,
        stage: Literal["PLAN", "ANALYZE", "VERIFY"],
        instruction: str,
        schema: type[T],
        data: dict[str, object],
    ) -> T:
        schema_json = json.dumps(schema.model_json_schema(), ensure_ascii=False)
        capabilities = ""
        if not self._bank_search_available:
            capabilities = (
                "\nВ этом запуске поиск банковских материалов НЕ подключён. "
                "Не запрашивай query или refine_search для нового поиска. "
                "Можно открыть только fragment_ids из context.bank_materials. "
                "Отсутствие позиции банка допустимо; оцени достаточность имеющихся оснований."
            )
        response, _ = await self._invoke(
            stage,
            prompts.COMMON + "\n" + instruction + capabilities + "\nJSON Schema:\n" + schema_json,
            json.dumps(data, ensure_ascii=False),
            max_output_tokens=self._settings.max_output_tokens,
        )
        text = str(response.text).strip()
        fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", text, flags=re.DOTALL)
        if fenced:
            text = fenced.group(1)
        try:
            parsed: object = json.loads(
                text, object_pairs_hook=_unique_object, parse_constant=_reject_constant
            )
            return schema.model_validate(parsed)
        except ValueError:
            raise ModelOutputError("The model did not return a valid structured response") from None

    async def _invoke(
        self,
        stage: Literal["PLAN", "ANALYZE", "VERIFY", "CHECK_API"],
        system: str,
        data: str,
        *,
        max_output_tokens: int,
    ) -> tuple[AIMessage, CallUsage]:
        try:
            # Explicitly suppress tracing even if the host has LangSmith enabled.
            with tracing_context(enabled=False):
                response = await self._chat.ainvoke(
                    [SystemMessage(content=system), HumanMessage(content=data)],
                    config={"callbacks": []},
                    # Preserve the widely supported Chat Completions max_tokens
                    # spelling; ChatOpenAI otherwise renames its constructor arg.
                    extra_body={"max_tokens": max_output_tokens},
                )
        except APITimeoutError:
            raise TimeoutError("The gateway request timed out") from None
        except APIStatusError as error:
            if "budget has been exceeded" in str(error.body).casefold():
                raise ModelBudgetExceededError("The shared gateway budget is exhausted") from None
            raise
        metadata = response.usage_metadata
        usage = CallUsage(
            stage=stage,
            model=self._settings.model,
            input_tokens=metadata["input_tokens"] if metadata else None,
            output_tokens=metadata["output_tokens"] if metadata else None,
            total_tokens=metadata["total_tokens"] if metadata else None,
        )
        finish_reason = response.response_metadata.get("finish_reason")
        # Save before format validation or callbacks: rejected output still costs tokens.
        await self.usage_journal.append(
            usage, finish_reason=finish_reason if isinstance(finish_reason, str) else None
        )
        if self._on_usage is not None:
            self._on_usage(usage)
        if finish_reason not in {None, "stop"} or not str(response.text).strip():
            raise ModelOutputError("The model response was empty, truncated or refused")
        return response, usage


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Nonstandard JSON constant")
