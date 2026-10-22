"""Extraction model selection is independent from the interpretation agent."""

import os
from collections.abc import Mapping
from typing import Final

from pydantic import TypeAdapter

from agent.settings import GatewayModelName, GatewaySettings

DEFAULT_EXTRACTION_MODEL: Final = "google/gemma-4-26b-a4b-it"


def extraction_model(environ: Mapping[str, str] | None = None) -> GatewayModelName:
    values = os.environ if environ is None else environ
    return TypeAdapter[GatewayModelName](GatewayModelName).validate_python(
        values.get("RECOMMENDATIONS_LLM_MODEL", DEFAULT_EXTRACTION_MODEL)
    )


def gateway_settings(environ: Mapping[str, str] | None = None) -> GatewaySettings:
    values = dict(os.environ if environ is None else environ)
    values["ALFA_LLM_MODEL"] = extraction_model(values)
    return GatewaySettings.from_env(values)
