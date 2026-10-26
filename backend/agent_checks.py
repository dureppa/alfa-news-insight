"""Short UI checks grounded in the chosen mechanism and its explicit unknowns."""

from agent.contracts import Hypothesis


def _has(text: str, *parts: str) -> bool:
    return any(part in text for part in parts)


def _normalize(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def _business_checks(mechanism: str, fields: tuple[str, ...]) -> list[str]:
    """Prioritize operational unknowns over incidental financial product flags."""
    checks: list[str] = []
    gaps = "\n".join(fields)
    if _has(mechanism, "закуп", "новых партий", "себестоим", "марж"):
        if _has(gaps, "поставщик"):
            checks.append(
                "Проверьте, затрагивает ли изменение ваших поставщиков и закупаемые товары."
            )
        if any(_has(field, "контракт", "договор") and "закуп" in field for field in fields):
            checks.append(
                "Сверьте цены и сроки ближайших закупок с условиями заключённых договоров."
            )
        elif _has(gaps, "закупочн", "закупк"):
            checks.append("Уточните цены и условия предстоящих закупок.")
        if _has(gaps, "запас"):
            checks.append("Оцените имеющиеся запасы и потребность в новых закупках.")
    if checks:
        return checks
    if _has(mechanism, "требован", "прослеживаем", "учетн", "процедур"):
        if _has(gaps, "состав поставляемых товаров", "состав товаров", "ассортимент"):
            checks.append("Проверьте, какие товары компании подпадают под требование.")
        if _has(gaps, "учетн", "готовность системы", "готовность информационной системы"):
            checks.append("Уточните, какие доработки нужны в учётной системе и рабочих процедурах.")
        if _has(gaps, "объем поставок", "объем и структура поставок"):
            checks.append(
                "Уточните объём поставок, подпадающих под требование, чтобы оценить масштаб подготовки."
            )
    return checks


def _deposit_checks(mechanism: str, gaps: str) -> list[str]:
    if not _has(mechanism, "депозит", "размещен", "свободных средств"):
        return []
    checks: list[str] = []
    if _has(gaps, "свободных средств", "свободные средства"):
        checks.append(
            "Проверьте, есть ли свободные средства для нового размещения и какая сумма доступна."
        )
    if _has(gaps, "ставк", "условия", "параметры депозит"):
        checks.append(
            "Сравните доступные ставки по депозитам для компаний при одинаковых сумме, сроке и валюте."
        )
    if _has(gaps, "срок", "действующие депозит", "параметры депозит"):
        checks.append(
            "Проверьте сроки окончания действующих депозитов и условия нового размещения или продления."
        )
    if _has(gaps, "валют"):
        checks.append(
            "Уточните валюту планируемого размещения и сравнивайте предложения в той же валюте."
        )
    return checks


def _financing_checks(gaps: tuple[str, ...]) -> list[str]:
    checks: list[str] = []
    credit = any("кредит" in gap for gap in gaps)
    leasing = any("лизинг" in gap for gap in gaps)
    if credit:
        checks.append("Проверьте, есть ли у компании действующие кредитные договоры.")
    if leasing:
        checks.append(
            "Проверьте, есть ли действующие договоры лизинга; если есть, уточните график платежей и условия их изменения."
        )
    rate_type = any(
        _has(gap, "тип ставки", "фиксирован", "плавающ")
        or ("ставк" in gap and _has(gap, "кредит", "договор", "спред"))
        or gap in {"rate_type", "interest_rate_type"}
        for gap in gaps
    )
    revision = any(_has(gap, "пересмотр", "пролонгац") for gap in gaps)
    if rate_type and revision:
        checks.append(
            "Если есть действующий договор, уточните тип ставки, от чего она зависит, дату и условия пересмотра."
        )
    elif rate_type:
        checks.append(
            "Если есть действующий договор, уточните тип ставки: фиксированная или плавающая, и от чего она зависит."
        )
    elif revision:
        checks.append(
            "Если есть действующий договор, проверьте дату и условия пересмотра ставки или продления договора."
        )
    return checks


def _tax_checks(mechanism: str, gaps: str) -> list[str]:
    if not _has(mechanism, "налог", "ндс", "акциз"):
        return []
    checks: list[str] = []
    if _has(gaps, "налоговый режим", "налогового режима", "система налогообложения"):
        checks.append(
            "Уточните налоговый режим компании и проверьте, затрагивает ли его изменение."
        )
    if _has(gaps, "операци", "товар", "вид деятельности", "выручк", "оборот"):
        checks.append(
            "Проверьте, какие операции, товары или виды деятельности компании подпадают под изменение."
        )
    if _has(gaps, "вступления", "срок", "статус поправ", "статус закон", "принят"):
        checks.append(
            "Проверьте статус изменения и дату вступления в силу; отделите предложение от принятой нормы."
        )
    return checks


def _sales_checks(mechanism: str, gaps: str) -> list[str]:
    if not _has(mechanism, "продаж", "спрос", "сбыт", "выручк"):
        return []
    checks: list[str] = []
    if _has(gaps, "канал продаж", "каналы продаж", "доля онлайн", "доля интернет"):
        checks.append(
            "Уточните долю продаж через затронутый канал и её значение для выручки компании."
        )
    if _has(gaps, "структура выручки", "структура продаж", "структура спроса", "ассортимент"):
        checks.append("Сопоставьте затронутые товары и покупателей со структурой продаж компании.")
    if _has(
        gaps,
        "динамика спроса",
        "динамика продаж",
        "динамика собственных продаж",
        "объем продаж",
        "объем спроса",
    ):
        checks.append(
            "Проверьте динамику собственных продаж за сопоставимый период, прежде чем переносить общий тренд на компанию."
        )
    return checks


def _supply_checks(mechanism: str, gaps: str) -> list[str]:
    if not _has(mechanism, "постав", "логист", "экспорт", "импорт", "тамож", "санкц"):
        return []
    checks: list[str] = []
    if _has(gaps, "страна", "страны", "географ", "контрагент", "поставщик"):
        checks.append(
            "Проверьте, есть ли у компании поставки или контрагенты, которых касается изменение."
        )
    if _has(gaps, "маршрут", "транспорт", "сроки постав", "стоимость достав", "стоимость логист"):
        checks.append(
            "Сверьте маршруты, сроки и стоимость затронутых поставок с действующими условиями."
        )
    if _has(gaps, "лицензи", "разрешени", "таможенн"):
        checks.append(
            "Уточните, какие разрешения и таможенные процедуры нужны для затронутых товаров и операций."
        )
    return checks


def hypothesis_checks(hypotheses: tuple[Hypothesis, ...]) -> str | None:
    """Render up to three checks without changing the draft or inventing facts.

    Explicit operational/deposit gaps take priority within their mechanism.
    Unrecognized unknowns stay in limitations. Profile flags, source fragments
    and technical provenance fields never generate actions on their own.
    """
    checks: list[str] = []
    for hypothesis in hypotheses:
        gaps = tuple(_normalize(field) for field in hypothesis.missing_company_fields)
        text = "\n".join(gaps)
        mechanism = _normalize(hypothesis.mechanism)
        matched = (
            _tax_checks(mechanism, text)
            or _business_checks(mechanism, gaps)
            or _sales_checks(mechanism, text)
            or _supply_checks(mechanism, text)
            or _deposit_checks(mechanism, text)
        )
        if not matched:
            matched = (
                _financing_checks(gaps)
                if _has(mechanism, "кредит", "лизинг", "финансирован", "заимствован", "долг")
                else []
            )
            if _has(mechanism, "курс", "валют", "юан") and _has(
                text, "валют", "направление торговли"
            ):
                matched.append(
                    "Уточните валюту расчётов, направление торговли и ближайшие платежи, чтобы проверить применимость курсового изменения."
                )
        checks.extend(matched)
    selected = tuple(dict.fromkeys(checks))[:3]
    return "\n".join(f"{number}. {text}" for number, text in enumerate(selected, 1)) or None
