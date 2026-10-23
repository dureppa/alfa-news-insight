"""UI actions must follow explicit hypothesis gaps, never imply a known contract."""

import pytest

from agent.contracts import Hypothesis
from backend.agent_checks import hypothesis_checks


def hypothesis(*gaps: str) -> Hypothesis:
    return Hypothesis(
        id="test",
        mechanism="Кредит, лизинг, депозиты и валюта: это не основание для действий.",
        company_fact_ids=("company:test",),
        event_fact_ids=("event:test",),
        missing_company_fields=gaps,
    )


def test_no_actions_are_invented_from_mechanism_or_technical_fields() -> None:
    assert hypothesis_checks((hypothesis(),)) is None
    assert (
        hypothesis_checks(
            (hypothesis("profile_as_of", "revenue_unit", "revenue_validity", "unknown_code"),)
        )
        is None
    )
    # Unrecognized natural-language gaps remain in limitations, without invented checks.
    assert hypothesis_checks((hypothesis("условия государственной программы"),)) is None


def test_financing_checks_are_conditional_and_in_stable_priority_order() -> None:
    result = hypothesis_checks(
        (
            hypothesis(
                "profile_as_of",
                "параметры кредитного портфеля (сумма, ставка, срок)",
                "тип ставки и даты пересмотра/пролонгации",
                "параметры лизинговых договоров",
                "revenue_unit",
                "revenue_validity",
            ),
        )
    )
    assert result is not None
    lines = result.splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("1. Проверьте, есть ли у компании действующие кредитные")
    assert lines[1].startswith("2. Если есть действующий договор")
    assert "дату и условия" in lines[1]
    assert lines[2].startswith("3. Проверьте, есть ли действующие договоры лизинга")
    assert "profile_as_of" not in result and "revenue_" not in result


@pytest.mark.parametrize(
    "gap, expected, absent",
    [
        ("тип ставки", "тип ставки", "дату"),
        ("дата пересмотра", "дату и условия", "тип ставки"),
        ("параметры депозитов", "депозиты", "кредит"),
        ("валюта операций неизвестна", "есть ли операции", "импорт"),
        ("interest_rate_type", "тип ставки", "interest_rate_type"),
    ],
)
def test_only_matching_actions_are_used(gap: str, expected: str, absent: str) -> None:
    result = hypothesis_checks((hypothesis(gap),))
    assert result is not None and len(result.splitlines()) == 1
    assert expected in result and absent not in result


def test_duplicate_actions_and_multiple_hypotheses_share_three_action_limit() -> None:
    first = hypothesis(
        "тип ставки", "тип ставки", "дата пересмотра", "параметры кредитов", "лизинг"
    )
    second = hypothesis("параметры депозитов", "валюта операций")
    assert hypothesis_checks((first, second, first)) == hypothesis_checks((first,))
    assert first.missing_company_fields[0] == "тип ставки"
