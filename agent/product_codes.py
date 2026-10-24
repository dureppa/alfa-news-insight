"""Trusted case glossary, separate from raw company evidence and ML implementation."""

from collections.abc import Mapping
from types import MappingProxyType
from typing import Final

from agent.contracts import AgentContext

PRODUCT_CODE_SOURCE: Final = "case:appendix-1:page-15:sha256=e9dcd7e0f68ff8664e2fcc5b3124632acb7accc671a29fcdd971daf6353143ef"
PRODUCT_CODES: Final[Mapping[str, str]] = MappingProxyType(
    {
        "CL_PRODUCT_RKO_MARK": "наличие расчетно-кассового обслуживания",
        "CL_PRODUCT_GAR_MARK": "наличие банковских гарантий",
        "CL_PRODUCT_LOA_MARK": "наличие кредитных продуктов",
        "CL_PRODUCT_LEA_MARK": "наличие лизинговых продуктов",
        "CL_PRODUCT_DEP_MARK": "наличие депозитных продуктов",
        "CL_PRODUCT_ZPP_MARK": "наличие зарплатного проекта",
        "FACTORING_MARK": "наличие факторингового продукта",
    }
)


def agent_context_payload(context: AgentContext) -> dict[str, object]:
    """Add only known code definitions; preserve original context, IDs and quotes."""
    present = {
        code: meaning
        for code, meaning in PRODUCT_CODES.items()
        if any(
            fact.id.rsplit(":", 1)[-1] == code or fact.text.startswith(code + ":")
            for fact in context.company.facts
        )
    }
    return {
        "context": context.model_dump(
            mode="json", exclude={"bank_materials": {"__all__": {"origin"}}}
        ),
        "product_code_definitions": present,
        "product_code_definitions_source": PRODUCT_CODE_SOURCE,
    }
