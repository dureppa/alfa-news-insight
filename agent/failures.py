"""Classify service failures without exposing provider bodies or credentials."""

from openai import APIConnectionError, APIStatusError, APITimeoutError
from pydantic import ValidationError

from agent.execution import ErrorCode
from agent.ports import ModelBudgetExceededError, ModelOutputError


def model_failure_code(error: Exception) -> ErrorCode | None:
    if isinstance(error, ModelBudgetExceededError):
        return "budget_exceeded"
    if isinstance(error, (TimeoutError, APITimeoutError)):
        return "timeout"
    if isinstance(error, APIStatusError):
        # Inspect only to classify; no original provider text leaves this function.
        body = str(error.body).casefold()
        if error.status_code == 402 or any(
            message in body
            for message in (
                "budget has been exceeded",
                "budget limit exceeded",
                "insufficient credits",
            )
        ):
            return "budget_exceeded"
        if error.status_code in {401, 403}:
            return "model_access"
        if error.status_code == 429 or error.status_code >= 500:
            return "model_unavailable"
    if isinstance(error, APIConnectionError):
        return "model_unavailable"
    if isinstance(error, (ModelOutputError, ValidationError)):
        return "invalid_response"
    return None
