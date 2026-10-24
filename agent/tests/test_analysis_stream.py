"""Analysis text can be watched while the validated draft is still returned whole."""

import asyncio
import json
from pathlib import Path

import httpx2

from agent.contracts import AgentContext, AnalysisDraft
from agent.execution import AnalysisPlan
from agent.gateway import LangChainGatewayModel
from agent.settings import DEFAULT_MODEL
from agent.tests.test_gateway import response, settings
from agent.verification import verify_grounding


def test_analysis_reports_a_closed_field_before_the_rest_of_the_form(
    context: AgentContext, draft: AnalysisDraft, tmp_path: Path
) -> None:
    payload = json.dumps(
        {
            "mechanism": "Новый механизм для компании",
            "text": "Почему это важно компании",
            "conditions": [],
            "missing_company_fields": [],
            "bank_evidence_ids": [],
        },
        ensure_ascii=False,
    )
    seen: list[str] = []
    drafts: list[AnalysisDraft] = []

    class _Progress:
        async def begin_analysis(self) -> None:
            return None

        async def begin_verification(self) -> None:
            seen.append("VERIFY_STARTED")

        async def accept_text(self, accumulated: str) -> None:
            seen.append(accumulated)

        async def accept_draft(self, _context: AgentContext, received: AnalysisDraft) -> None:
            drafts.append(received)

    def handle(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        if not body.get("stream"):
            assert seen[-1] == "VERIFY_STARTED"
            assert body["max_tokens"] == settings().verify_max_output_tokens
            assert body["response_format"] == {"type": "json_object"}
            return response('{"action":"finalize","reason":"Scripted verification"}')
        assert body["stream"] is True
        assert body["stream_options"] == {"include_usage": True}
        assert body["model"] == DEFAULT_MODEL
        assert body["max_tokens"] == settings().max_output_tokens
        assert body["response_format"] == {"type": "json_object"}
        return httpx2.Response(
            200,
            content=_frames(payload),
            headers={"content-type": "text/event-stream"},
        )

    plan = AnalysisPlan(action="analyze", reason="Synthetic plan", hypotheses=draft.hypotheses)

    async def scenario() -> None:
        async with LangChainGatewayModel(
            settings().model_copy(update={"usage_dir": tmp_path / "usage"}),
            transport=httpx2.MockTransport(handle),
            analysis_progress=_Progress(),
        ) as model:
            generated = await model.analyze(context, plan, previous_draft=None, feedback=None)
            reviewed = await model.verify(context, generated, verify_grounding(context, generated))
            assert reviewed.decision.action == "finalize"
            records = [
                json.loads(line) for line in model.usage_journal.path.read_text().splitlines()
            ]
            assert len(records) == 2
            assert records[0]["total_tokens"] == 16
            assert records[1]["total_tokens"] == 15

    asyncio.run(scenario())

    assert any(
        "Новый механизм для компании" in text and "Почему это важно компании" not in text
        for text in seen
    )
    assert drafts[0].hypotheses[0].mechanism == "Новый механизм для компании"
    assert drafts[0].claims[-1].text == "Почему это важно компании"


def _frames(text: str) -> bytes:
    pieces = [text[index : index + 8] for index in range(0, len(text), 8)]
    lines = [
        "data: "
        + json.dumps(
            {
                "id": "chunk",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": DEFAULT_MODEL,
                "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
            },
            ensure_ascii=False,
        )
        + "\n\n"
        for piece in pieces
    ]
    lines.append(
        "data: "
        + json.dumps(
            {
                "id": "chunk",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": DEFAULT_MODEL,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }
        )
        + "\n\n"
    )
    lines.append(
        "data: "
        + json.dumps(
            {
                "id": "chunk",
                "object": "chat.completion.chunk",
                "created": 1,
                "model": DEFAULT_MODEL,
                "choices": [],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            }
        )
        + "\n\n"
    )
    lines.append("data: [DONE]\n\n")
    return "".join(lines).encode()
