"""Immutable completed-run snapshots; no credentials, debug bodies or cache policy."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from agent.contracts import AgentContext, AgentModel, NonBlank
from agent.execution import RunResult
from agent.usage import UsageRecord


class RunMetadata(AgentModel):
    model: NonBlank
    prompt_version: NonBlank
    max_output_tokens: Annotated[int, Field(strict=True, ge=64, le=8192)]
    plan_max_output_tokens: Annotated[int, Field(strict=True, ge=64, le=8192)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    verify_max_output_tokens: Annotated[int, Field(strict=True, ge=64, le=8192)] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    started_at: datetime
    completed_at: datetime

    @model_validator(mode="after")
    def validate_times(self) -> Self:
        if self.started_at.utcoffset() is None or self.completed_at.utcoffset() is None:
            raise ValueError("Run timestamps require time zones")
        if self.completed_at < self.started_at:
            raise ValueError("A run cannot complete before it starts")
        return self


class RunSnapshot(AgentModel):
    schema_version: Literal[1] = 1
    run_id: UUID
    metadata: RunMetadata
    input_context: AgentContext
    result: RunResult
    usage_records: tuple[UsageRecord, ...] = ()

    @model_validator(mode="after")
    def validate_scope_and_usage(self) -> Self:
        if (
            self.input_context.company != self.result.context.company
            or self.input_context.event != self.result.context.event
            or self.input_context.audience_role != self.result.context.audience_role
        ):
            raise ValueError("Run results cannot replace the input company, event or audience role")
        call_ids = [record.call_id for record in self.usage_records]
        if len(set(call_ids)) != len(call_ids) or len(call_ids) > self.result.model_calls:
            raise ValueError("Usage records must represent distinct calls of this run")
        for record in self.usage_records:
            if (
                record.run_id != self.run_id
                or record.model != self.metadata.model
                or record.prompt_version != self.metadata.prompt_version
                or record.stage in {"CHECK_API", "EXTRACT", "EXPLAIN"}
            ):
                raise ValueError("Usage record belongs to another run or configuration")
        return self
