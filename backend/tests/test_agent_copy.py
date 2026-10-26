"""Client wording preserves uncertainty, numbers and complete diagnostic coverage."""

from backend.agent_copy import client_analysis_text, client_limitations


def test_product_flags_do_not_become_contracts_or_absence_in_other_banks() -> None:
    text = (
        "CL_PRODUCT_LEA_MARK: 1.0; CL_PRODUCT_LOA_MARK: 0.0. "
        "Если ставка 14% подтвердится, условия договора всё равно неизвестны."
    )
    result = client_analysis_text(text)
    assert "CL_PRODUCT" not in result
    assert "наличие лизинговых продуктов: отмечено в данных" in result
    assert "наличие кредитных продуктов: не отмечено в данных" in result
    assert (
        "14%" in result and "Если" in result and "условия договора всё равно неизвестны" in result
    )
    assert "действующий договор" not in result and "нет кредитов" not in result


def test_unrecognized_values_and_financial_claims_are_not_repaired() -> None:
    text = "CL_PRODUCT_LEA_MARK: 0.5; неизвестный код OTHER_MARK. Сумма 1.0 млн, ставка 0.0%."
    result = client_analysis_text(text)
    assert "0.5" in result and "OTHER_MARK" not in result
    assert "параметр компании" in result
    assert "Сумма 1.0 млн, ставка 0.0%" in result
    assert "отмечено в данных" not in result
    plain = "При продлении договора условия могут измениться. Их нужно проверить."
    assert client_analysis_text(plain) == plain


def test_unknowns_and_warnings_are_readable_but_not_silently_discarded() -> None:
    result = client_limitations(
        ("Прогноз ещё не подтверждён",),
        ("profile_as_of", "revenue_unit", "revenue_validity", "unknown_field", "ставка договора"),
        (
            "profile_date_unknown; custom_warning",
            "Дата среза профиля компании.",
            "OCR: число 14% нужно сверить по оригиналу.",
        ),
    )
    assert result is not None
    assert result.count("Неизвестно, когда обновлялись сведения") == 1
    assert "в каких единицах указана выручка" in result
    assert "Достоверность данных о выручке не подтверждена" in result
    assert "Не удалось уточнить один из параметров компании" in result
    assert "предупреждение о качестве" in result
    assert "Нет данных: ставка договора" in result
    assert "OCR: число 14% нужно сверить по оригиналу." in result
    assert all(line.startswith("• ") for line in result.splitlines())
    assert "profile_" not in result and "unknown_field" not in result
    assert client_limitations((), (), ()) is None


def test_internal_ocr_status_is_hidden_but_specific_numeric_risk_and_dates_remain() -> None:
    result = client_limitations(
        (),
        (),
        (
            "Текст PDF не прошёл ручную проверку.; Дата публикации документа неизвестна.",
            "Фрагмент выделен из текста документа. Ошибки распознавания могут сохраняться.",
            "OCR: число 14% нужно сверить по оригиналу.",
        ),
    )
    assert result is not None
    assert (
        "ручную проверку" not in result and "Ошибки распознавания могут сохраняться" not in result
    )
    assert "Дата публикации документа неизвестна" in result
    assert "14%" in result


def test_plain_wording_preserves_contract_uncertainty_and_numbers() -> None:
    text = (
        "У компании в банковском наборе отмечен кредитный продукт. "
        "Действующий договор и его параметры по данным профиля не подтверждены — это только признак продуктовой линейки. "
        "Если ставка 14% пересматривается, условия могут измениться; при фиксированной ставке договор не меняется автоматически."
    )
    rendered = client_analysis_text(text)
    assert len(rendered) < len(text)
    assert "Наличие и условия действующего договора не подтверждены." in rendered
    assert "14%" in rendered and "Если ставка" in rendered
    assert "могут измениться. При фиксированной ставке" in rendered
    assert "не меняется автоматически" in rendered
    quoted = "В обзоре сказано: «по имеющимся данным не установлено». Дата — 2026-09-11."
    assert client_analysis_text(quoted) == quoted


def test_only_explicit_nonessential_historical_aside_is_relocated() -> None:
    from backend.agent_copy import client_analysis_block

    main = "Если ставка пересматривается, условия кредита могут измениться."
    aside = "Для ориентира: сентябрьский обзор банка ожидал 12% на конец 2027 года — это не текущий прогноз."
    rendered, notes = client_analysis_block(main + " " + aside)
    assert rendered == main and notes == (aside,)
    limits = client_limitations((), (), (), notes=notes)
    assert limits is not None and aside in limits and "12%" in limits and "2027" in limits
    # A qualifier must stay next to its conclusion, even after an aside marker.
    conditional = (
        "Для ориентира: старый обзор — не текущий прогноз, но эффект зависит от типа ставки."
    )
    assert client_analysis_block(main + " " + conditional) == (main + " " + conditional, ())
    contract = (
        "Для ориентира: старый обзор — не текущий прогноз и не подтверждает условия договора."
    )
    assert client_analysis_block(main + " " + contract) == (main + " " + contract, ())
    unmarked = "В сентябрьском обзоре банк ожидал 12% на конец 2027 года."
    assert client_analysis_block(main + " " + unmarked) == (main + " " + unmarked, ())
    assert client_analysis_block(aside) == (aside, ())


def test_deduplication_retains_distinct_dates_values_and_negation() -> None:
    result = client_limitations(
        ("Ставка 14%", "ставка 14%.", "Ставка 15%", "Ставка не 14%", "Профиль обновлён 2026-09-11"),
        ("дата, на которую актуален профиль", "дата актуальности сведений о продуктах компании"),
        ("profile_date_unknown",),
    )
    assert result is not None
    assert result.count("когда обновлялись сведения") == 1
    assert result.count("• Ставка 14%.") == 1
    assert "Ставка 15%" in result and "Ставка не 14%" in result
    assert "Профиль обновлён 2026-09-11" in result


def test_archived_readability_cases_keep_numbers_conditions_and_full_aside() -> None:
    import json
    import re
    from pathlib import Path

    from backend.agent_copy import client_analysis_block

    report = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "agent/evaluations/answer-quality-results-20261025.json"
        ).read_text()
    )
    for case in report["cases"]:
        if case["status"] != "finalized":
            continue
        why, why_notes = client_analysis_block(case["why_company"])
        impact, impact_notes = client_analysis_block(case["impact"])
        before = case["why_company"] + " " + case["impact"]
        after = " ".join((why, impact, *why_notes, *impact_notes))
        assert re.findall(r"\d+(?:[.,]\d+)?%?", before) == re.findall(r"\d+(?:[.,]\d+)?%?", after)
        if case["id"] == "rate_credit":
            assert len(why) + len(impact) < 0.75 * len(before)
            assert "Если у компании есть действующий кредит" in impact
            assert "неизвестны базовая ставка и спред" in impact
            assert len(impact_notes) == 1 and "не текущий прогноз" in impact_notes[0]
        if case["id"] == "rate_leasing":
            assert "При фиксированной ставке" in impact
        if case["id"] == "equipment_prices":
            assert "если компания закупает напрямую" in impact
            assert "Ранее заключённые договоры объявление не меняет" in impact


def test_unknown_internal_field_names_do_not_leak_into_customer_analysis():
    from backend.agent_copy import client_analysis_text

    text = "Если CUSTOM_INTERNAL_FIELD подтвердится, проверьте договор."
    rendered = client_analysis_text(text)
    assert "CUSTOM_INTERNAL_FIELD" not in rendered
    assert "Если" in rendered and "проверьте договор" in rendered
