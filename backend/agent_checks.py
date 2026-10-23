"""Conservative UI actions from explicit gaps of the selected hypotheses.

No new analysis: unmatched gaps remain in limitations, never guessed from profile flags.
"""

from agent.contracts import Hypothesis


def hypothesis_checks(hypotheses: tuple[Hypothesis, ...]) -> str | None:
    """Render at most three distinct checks, preserving conditional applicability.

    Only recognized gaps in the hypothesis trigger a question. Technical provenance
    fields (including unknown codes) are retained by the adapter in limitations.
    """
    checks: list[str] = []
    for hypothesis in hypotheses:
        gaps = tuple(
            " ".join(field.casefold().replace("ё", "е").split())
            for field in hypothesis.missing_company_fields
        )
        # Each predicate matches an explicit gap, not a keyword in the mechanism,
        # a full profile, a ranking explanation or an unrelated bank fragment.
        credit = any("кредит" in gap for gap in gaps)
        leasing = any("лизинг" in gap for gap in gaps)
        deposit = any("депозит" in gap for gap in gaps)
        rate_type = any(
            "тип ставки" in gap
            or "фиксирован" in gap
            or "плавающ" in gap
            or gap in {"rate_type", "interest_rate_type"}
            for gap in gaps
        )
        revision = any("пересмотр" in gap or "пролонгац" in gap for gap in gaps)
        if credit:
            checks.append(
                "Проверьте, есть ли у компании действующие кредитные договоры: отметка о кредитном продукте сама по себе этого не подтверждает."
            )
        if rate_type and revision:
            checks.append(
                "Если есть действующий договор, уточните тип ставки (фиксированная или плавающая), дату и условия ее пересмотра или продления договора."
            )
        elif rate_type:
            checks.append(
                "Если есть действующий договор, уточните тип ставки: фиксированная или плавающая, и от чего она зависит."
            )
        elif revision:
            checks.append(
                "Если есть действующий договор, проверьте дату и условия пересмотра ставки или продления договора."
            )
        if leasing:
            checks.append(
                "Проверьте, есть ли действующие договоры лизинга; если есть, уточните график платежей и условия их изменения."
            )
        if deposit:
            checks.append(
                "Проверьте, есть ли действующие депозиты; если есть, уточните срок окончания и условия изменения ставки при продлении."
            )
        if any("валют" in gap for gap in gaps):
            checks.append(
                "Уточните, есть ли операции или обязательства в иностранной валюте и в какой: без этого валютное влияние не определено."
            )
    selected = tuple(dict.fromkeys(checks))[:3]
    return "\n".join(f"{number}. {text}" for number, text in enumerate(selected, 1)) or None
