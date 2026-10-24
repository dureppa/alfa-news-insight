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
    assert "0.5" in result and "OTHER_MARK" in result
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
