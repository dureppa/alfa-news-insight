"""Visible checks must follow the selected mechanism and actual unknowns."""

import pytest

from agent.contracts import Hypothesis
from backend.agent_checks import hypothesis_checks
from backend.live_review import sections_from_draft


def hypothesis(
    *gaps: str, mechanism: str = "Условия финансирования могут измениться."
) -> Hypothesis:
    return Hypothesis(
        id="test",
        mechanism=mechanism,
        company_fact_ids=("company:test",),
        event_fact_ids=("event:test",),
        missing_company_fields=gaps,
    )


def test_no_actions_are_invented_from_mechanism_or_technical_fields() -> None:
    assert hypothesis_checks((hypothesis(),)) is None
    assert hypothesis_checks((hypothesis("profile_as_of", "revenue_unit", "unknown_code"),)) is None
    assert hypothesis_checks((hypothesis("условия государственной программы"),)) is None
    # Even a financial gap must not displace a non-financial mechanism.
    assert (
        hypothesis_checks(
            (hypothesis("параметры кредита", mechanism="Новое требование к маркировке товаров."),)
        )
        is None
    )


def test_financing_checks_establish_contract_before_rate_conditions() -> None:
    result = hypothesis_checks(
        (
            hypothesis(
                "profile_as_of",
                "параметры кредитного портфеля (сумма, ставка, срок)",
                "тип ставки и даты пересмотра/пролонгации",
                "параметры лизинговых договоров",
                "revenue_unit",
            ),
        )
    )
    assert result is not None
    lines = result.splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("1. Проверьте, есть ли у компании действующие кредитные")
    assert lines[1].startswith("2. Проверьте, есть ли действующие договоры лизинга")
    assert lines[2].startswith("3. Если есть действующий договор")
    assert "дату и условия" in lines[2]
    assert "привязку к ключевой" not in result
    assert "profile_as_of" not in result and "revenue_" not in result


@pytest.mark.parametrize(
    "gap, mechanism, expected, absent",
    [
        ("тип ставки", "Условия финансирования.", "тип ставки", "дату"),
        ("дата пересмотра", "Условия финансирования.", "дату и условия", "тип ставки"),
        ("условия депозитов", "Доходность размещения средств.", "депозитам для компаний", "кредит"),
        (
            "валюта операций неизвестна",
            "Курсовое изменение может затронуть расчёты.",
            "валюту расчётов",
            "импортирует",
        ),
        ("interest_rate_type", "Условия финансирования.", "тип ставки", "interest_rate_type"),
    ],
)
def test_only_matching_actions_are_used(
    gap: str, mechanism: str, expected: str, absent: str
) -> None:
    result = hypothesis_checks((hypothesis(gap, mechanism=mechanism),))
    assert result is not None and len(result.splitlines()) == 1
    assert expected in result and absent not in result


def test_duplicate_actions_and_multiple_hypotheses_share_three_action_limit() -> None:
    first = hypothesis(
        "тип ставки", "тип ставки", "дата пересмотра", "параметры кредитов", "лизинг"
    )
    second = hypothesis("условия депозитов", mechanism="Размещение средств.")
    assert hypothesis_checks((first, second, first)) == hypothesis_checks((first,))
    assert first.missing_company_fields[0] == "тип ставки"


@pytest.fixture(scope="module")
def archived_hypotheses() -> dict[str, Hypothesis]:
    # Authored fixtures; no archived company profiles or model outputs.
    return {
        "rate_leasing": hypothesis("лизинг", "тип ставки", mechanism="Условия финансирования."),
        "rate_credit": hypothesis(
            "параметры кредитов", "тип ставки", mechanism="Условия финансирования."
        ),
        "retail_deposit": hypothesis(
            "условия депозитов", mechanism="Доходность размещения средств."
        ),
        "corporate_deposits": hypothesis(
            "свободные средства", "условия депозитов", mechanism="Доходность размещения средств."
        ),
        "pharma_relevant": hypothesis(
            "ассортимент",
            "учётная система",
            "объём поставок",
            mechanism="Новое требование к товарам.",
        ),
        "equipment_prices": hypothesis(
            "поставщики", "закупочные договоры", "запасы", mechanism="Изменение стоимости закупок."
        ),
    }


@pytest.mark.parametrize(
    "case_id",
    [
        "rate_leasing",
        "rate_credit",
        "retail_deposit",
        "pharma_relevant",
        "equipment_prices",
        "corporate_deposits",
    ],
)
def test_archived_outputs_are_useful_without_rewriting_hypotheses(
    archived_hypotheses: dict[str, Hypothesis], case_id: str
) -> None:
    item = archived_hypotheses[case_id]
    raw = item.model_dump_json()
    result = hypothesis_checks((item,))
    assert result is not None and 1 <= len(result.splitlines()) <= 3
    assert item.model_dump_json() == raw
    if case_id == "equipment_prices":
        assert "поставщиков" in result and "закупок" in result and "запасы" in result
        assert "кредит" not in result
    elif case_id == "pharma_relevant":
        assert "товары" in result and "учётной системе" in result and "объём поставок" in result
        assert "лизинг" not in result and "кредит" not in result
    elif case_id in {"retail_deposit", "corporate_deposits"}:
        assert "депозит" in result and "плавающая" not in result
        assert "иностранной валюте" not in result and "обязательства" not in result
        if case_id == "corporate_deposits":
            assert result.startswith("1. Проверьте, есть ли свободные средства")
    else:
        assert result.startswith("1. Проверьте, есть ли")
        assert "тип ставки" in result


def test_live_draft_and_saved_card_share_checks(archived_hypotheses: dict[str, Hypothesis]) -> None:
    from agent.contracts import (
        AgentContext,
        AnalysisDraft,
        Citation,
        Claim,
        CompanyProfile,
        EventContext,
        SourceFragment,
    )

    item = archived_hypotheses["equipment_prices"]
    context = AgentContext(
        company=CompanyProfile(company_id="test"),
        event=EventContext(
            event_id="event",
            facts=(
                SourceFragment(
                    id="event:test",
                    source_id="source",
                    kind="event_fact",
                    text="Тестовый источник.",
                ),
            ),
        ),
    )
    draft = AnalysisDraft(
        hypotheses=(item,),
        claims=(
            Claim(
                id="event",
                kind="event_fact",
                text="Тестовый источник.",
                citations=(Citation(evidence_id="event:test", quote="Тестовый источник."),),
            ),
        ),
    )
    assert sections_from_draft(context, draft)["checkNext"] == hypothesis_checks((item,))


@pytest.mark.parametrize(
    "mechanism, gaps, expected",
    [
        (
            "Налоговые изменения могут затронуть обязательства компании.",
            (
                "налоговый режим компании",
                "вид деятельности и операции",
                "статус поправок и дата вступления",
            ),
            ("налоговый режим", "какие операции", "предложение от принятой нормы"),
        ),
        (
            "Рост онлайн-продаж может изменить структуру спроса.",
            ("доля онлайн-продаж", "структура продаж", "динамика собственных продаж"),
            ("долю продаж", "структурой продаж", "сопоставимый период"),
        ),
        (
            "Изменение маршрута может затронуть сроки импортных поставок.",
            ("страны и контрагенты", "маршруты и сроки поставок", "таможенные разрешения"),
            ("есть ли у компании поставки", "маршруты, сроки и стоимость", "таможенные процедуры"),
        ),
    ],
)
def test_new_topics_produce_actions_only_for_explicit_unknowns(
    mechanism: str, gaps: tuple[str, ...], expected: tuple[str, ...]
) -> None:
    item = hypothesis(*gaps, mechanism=mechanism)
    before = item.model_dump_json()
    result = hypothesis_checks((item,))
    assert result is not None and len(result.splitlines()) == 3
    assert all(text in result for text in expected)
    assert item.model_dump_json() == before
    assert hypothesis_checks((hypothesis(mechanism=mechanism),)) is None
    assert (
        hypothesis_checks((hypothesis("profile_as_of", "unknown_code", mechanism=mechanism),))
        is None
    )


def test_tax_and_sales_gaps_do_not_create_actions_for_an_unrelated_mechanism() -> None:
    item = hypothesis(
        "налоговый режим", "доля онлайн-продаж", "маршруты", mechanism="Условия размещения средств."
    )
    assert hypothesis_checks((item,)) is None
