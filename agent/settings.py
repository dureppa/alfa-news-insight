"""Gateway settings from the team's 2026-10-21 key instructions."""

import os
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated, Final, Literal, Self

from pydantic import Field, SecretStr, field_validator

from agent.contracts import AgentModel

PRIMARY_BASE_URL: Final = "https://changellenge.up.railway.app/v1"
RESERVE_BASE_URL: Final = "https://api.alfahack-gateway26.ru/v1"
DEFAULT_MODEL: Final = "deepseek/deepseek-v4.1-flash"
GatewayURL = Literal[
    "https://changellenge.up.railway.app/v1", "https://api.alfahack-gateway26.ru/v1"
]
GatewayModelName = Literal[
    "google/gemma-4-26b-a4b-it",
    "z-ai/glm-5.3-flash",
    "qwen/qwen3.6-35b-a3b",
    "deepseek/deepseek-v4.1-flash",
    "qwen/qwen3-vl-30b-a3b-instruct",
    "moonshotai/kimi-k2.6",
]


class GatewaySettings(AgentModel):
    api_key: SecretStr = Field(repr=False)
    usage_dir: Path = Path("agent/data/usage")
    debug_llm: bool = False
    base_url: GatewayURL = PRIMARY_BASE_URL
    model: GatewayModelName = DEFAULT_MODEL
    max_output_tokens: Annotated[int, Field(ge=64, le=8192)] = 4096
    plan_max_output_tokens: Annotated[int, Field(ge=64, le=8192)] = 8192
    verify_max_output_tokens: Annotated[int, Field(ge=64, le=8192)] = 8192
    json_mode: bool = True
    timeout_seconds: Annotated[float, Field(gt=0, le=90, allow_inf_nan=False)] = 90.0

    @field_validator("api_key")
    @classmethod
    def validate_key(cls, value: SecretStr) -> SecretStr:
        key = value.get_secret_value()
        if not key.startswith("sk-") or len(key) < 8 or any(char.isspace() for char in key):
            raise ValueError("ALFA_LLM_API_KEY must contain a team key without whitespace")
        return value

    @field_validator("base_url", mode="before")
    @classmethod
    def normalize_url(cls, value: object) -> object:
        return value.rstrip("/") if isinstance(value, str) else value

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Self:
        values = os.environ if environ is None else environ
        return cls.model_validate(
            {
                "api_key": SecretStr(values.get("ALFA_LLM_API_KEY", "")),
                "usage_dir": values.get("ALFA_LLM_USAGE_DIR", "agent/data/usage"),
                "debug_llm": values.get("ALFA_LLM_DEBUG", "false"),
                "base_url": values.get("ALFA_LLM_BASE_URL", PRIMARY_BASE_URL),
                "model": values.get("ALFA_LLM_MODEL", DEFAULT_MODEL),
                "max_output_tokens": values.get("ALFA_LLM_MAX_OUTPUT_TOKENS", "4096"),
                "timeout_seconds": values.get("ALFA_LLM_TIMEOUT_SECONDS", "90"),
                "plan_max_output_tokens": values.get("ALFA_LLM_PLAN_MAX_OUTPUT_TOKENS", "8192"),
                "verify_max_output_tokens": values.get("ALFA_LLM_VERIFY_MAX_OUTPUT_TOKENS", "8192"),
                "json_mode": values.get("ALFA_LLM_JSON_MODE", "true"),
            }
        )
