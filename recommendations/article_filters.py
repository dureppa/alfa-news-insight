"""Conservative lexical anchors before semantic ranking; not evidence of impact."""

import re

from recommendations.article_models import ArticleQuery
from recommendations.models import CompanyRecord

FILTER_VERSION = "facet-anchors-v4-source-topic-scope"
FINANCING = r"ключев\w*\s+ставк|ставк\w*.{0,100}кредит|кредит\w*.{0,100}ставк|лизинг|денежно.кредитн|\bдкп\b|стоимост\w*.{0,60}заимств"
DEPOSITS = r"депозит|вклад|\bссв\b|ключев\w*\s+ставк|денежно.кредитн|\bдкп\b"
SECTOR_ANCHORS = {
    "agriculture": r"сельхоз|аграр|зерн|рыб|урожа|фермер",
    "construction": r"строител|застрой|жилищ|ипотек",
    "finance": r"банк|финанс|кредит|страхов|ценн\w*\s+бумаг|бирж",
    "energy": r"энерг|электр|генерац",
    "transport": r"перевоз|транспорт|логист|фрахт",
    "real_estate": r"недвижим|аренд|жилищ",
    "healthcare": r"медицин|здравоохран|лекарств|фармацевт",
    "education": r"образован|обучени|школ|университет",
    "it": r"программ|цифров|информационн|телеком|связи",
    "hospitality": r"гостиниц|туризм|ресторан|общепит",
    "retail": r"розничн|ритейл|магазин|кассов|эквайр|потребительск\w*\s+спрос",
    "wholesale": r"оптов\w*\s+(?:торговл|продаж)|дистрибьютор|поставк\w*\s+товар",
}
GENERIC_ACTIVITY = {
    "торговля",
    "оптовая",
    "розничная",
    "предоставление",
    "прочих",
    "прочие",
    "прочая",
    "услуг",
    "услуги",
    "деятельность",
    "производство",
    "включенных",
    "включенные",
    "другие",
    "группировки",
    "кроме",
    "обеспечению",
    "специализированных",
    "программным",
    "программного",
    "обеспечением",
    "обеспечения",
    "продукцией",
    "продукции",
    "материалами",
    "принадлежностями",
    "устройствами",
}


def normalized(text: str) -> str:
    return " ".join(text.casefold().replace("ё", "е").split())


def activity_text(company: CompanyRecord) -> str:
    return next(
        (
            f.text.partition(": ")[2]
            for f in company.profile.facts
            if f.id.endswith(":MAINOKVED_NAME")
        ),
        "",
    )


def is_roundup(text: str) -> bool:
    return bool(
        re.match(r"дайджест\b|главное за\b|итоги недели\b|обзор новостей\b", normalized(text))
    )


def outside_scope(company: CompanyRecord, label: str, focus: str) -> bool:
    """Conservative source-scope heuristics, not a geographic or legal classifier."""
    if is_roundup(focus):
        return True
    foreign = re.search(
        r"\bсша\b|американ|европ|\bес\b|\bкнр\b|кита[йяею]|казахстан|армени|сири|великобрит|германи|франци|азербайджан|финлянд|узбекистан|таджикистан|япони|индии|индия|канад|австрали",
        focus,
    )
    domestic = re.search(r"росси|\bрф\b|рубл|банк\s+россии|госдум|росстат|\bфнс\b|минтруд", focus)
    connected = company.flags.get("FTS_FLAG") is True and any(
        normalized(country)[:5] in focus for country in company.countries
    )
    if foreign and not domestic and not connected:
        return True
    if (
        company.sector != "finance"
        and label != "валютные условия"
        and re.search(
            r"манипулирован\w*\s+рынком|инсайдерск|индекс\w*\s+(?:мосбирж|ртс)|торг\w*.{0,40}акци|ценн\w*\s+бумаг|цифров\w*\s+финансов\w*\s+актив",
            focus,
        )
    ):
        return True
    if (
        label in {"финансирование", "размещение средств"}
        and re.search(r"физическ\w*\s+лиц|населени|потребительск|ипотек", focus)
        and not re.search(r"юридическ\w*\s+лиц|для\s+(?:бизнес|предприяти)|корпоратив", focus)
    ):
        return True
    return bool(
        not re.search(r"маркетплейс", normalized(activity_text(company)))
        and re.search(r"налог\w*.{0,80}маркетплейс|маркетплейс\w*.{0,80}налог", focus)
        and not (
            company.sector in {"retail", "wholesale"}
            and re.search(r"продавц|поставщик|селлер", focus)
        )
    )


def facet_strength(
    company: CompanyRecord, query: ArticleQuery, text: str, *, focus: str | None = None
) -> int:
    """0 rejects; 1 context; 2 known product; 3 specific activity. Not impact certainty."""
    text = normalized(text[:50_000])
    focus = normalized(focus) if focus is not None else text
    if outside_scope(company, query.label, focus):
        return 0
    if query.label == "условия бизнеса" and re.match(
        r"рубль\b|доллар\b|юань\b|индекс\w*\b|нефть\b", focus
    ):
        return 0
    if query.label in {"финансирование", "размещение средств", "условия бизнеса"}:
        for scope, activity_pattern in (
            (r"ж/д|железнодорож", r"ж/д|железнодорож"),
            (r"авиакомпан", r"авиа"),
            (r"рыбн\w*\s+отрасл", r"рыб"),
        ):
            if re.search(scope, focus) and not re.search(
                activity_pattern, normalized(activity_text(company))
            ):
                return 0
    if (
        query.label == "деятельность компании"
        and company.sector in {"retail", "wholesale"}
        and re.search(r"экспорт|импорт|товарооборот", focus)
        and not (
            company.flags.get("FTS_FLAG") is True
            and any(normalized(c)[:5] in focus for c in company.countries)
        )
    ):
        return 0
    if (
        query.label in {"финансирование", "размещение средств", "расчеты бизнеса"}
        and re.search(r"физическ\w*\s+лиц|физлиц|населени|потребительск|ипотек", text)
        and not re.search(
            r"юридическ\w*\s+лиц|для\s+(?:компани|предприяти)|кредитовани\w*\s+(?:компани|предприяти)|бизнес|корпоратив",
            text,
        )
    ):
        return 0
    if query.label == "финансирование":
        return (
            (
                2
                if re.search(r"кредит|лизинг", focus)
                and not re.search(r"ключев\w*\s+ставк|денежно.кредитн|\bдкп\b", focus)
                else 1
            )
            if re.search(FINANCING, focus)
            else 0
        )
    if query.label == "размещение средств":
        if (
            re.search(r"максимальн\w*.{0,35}ставк", focus)
            and re.search(r"топ.?10|десят\w*\s+кредитн|мониторинг\w*.{0,50}максимальн", text)
            and not re.search(r"юридическ\w*\s+лиц|корпоратив", text)
        ):
            return 0  # CBR top-ten indicator concerns household deposits; see docs.
        return (
            (2 if re.search(r"депозит|вклад|\bссв\b", focus) else 1)
            if re.search(DEPOSITS, focus)
            else 0
        )
    if query.label == "зарплатные расходы":
        if re.match(r"рубль\b|доллар\b|юань\b|индекс\w*\b|нефть\b", focus):
            return 0
        payroll = r"\bмрот\b|минимальн\w*.{0,35}оплат\w*\s+труд|\bндфл\b|страхов\w*\s+взнос|зарплатн\w*\s+проект|правил\w*.{0,45}выплат\w*.{0,20}зарплат"
        if re.search(payroll, focus):
            return 2
        return (
            1
            if re.search(payroll, text)
            and re.search(r"зарплат|персонал|работодател|кадров|оплат\w*\s+труд", focus)
            else 0
        )
    if query.label == "расчеты бизнеса":
        return (
            2
            if re.search(
                r"расчетно.кассов|эквайр|\bсбп\b|платеж\w*.{0,40}(?:бизнес|предприяти)|тариф\w*.{0,40}расчетн",
                focus,
            )
            else 0
        )
    if query.label == "гарантии":
        return 2 if re.search(r"(?:банковск|независим)\w*\s+гарант", focus) else 0
    if query.label == "факторинг":
        return 2 if "факторинг" in focus else 0
    if query.label == "условия бизнеса":
        if re.search(
            r"сверхприбыл|сверхдоход|ипотек|материнск|физическ\w*\s+лиц|потребительск\w*\s+кредит",
            focus,
        ):
            return 0  # No confirmed eligibility/threshold; revenue is not used.
        topic = re.search(
            r"\bндс\b|налог|страхов\w*\s+взнос|кассов\w*\s+(?:аппарат|чек|техник)", focus
        )
        measure = re.search(
            r"поправ|законопроект|измен|повыс|сниз|установ|ввод|введ|предлож|обсужд|обнов", focus
        )
        general = re.search(
            r"бизнес|экономик|предприяти|работодател|предпринимател|налогоплательщик|компани|организаци|\bндс\b|кассов",
            focus,
        )
        return 1 if topic and measure and general else 0
    if query.label == "валютные условия":
        return (
            2
            if re.search(r"валют|рубл|доллар|юан|евро", focus)
            and (re.search(r"курс|укреп|ослаб|подорож|подешев|валютн\w*\s+рын", focus))
            else 0
        )
    if query.label == "внешняя торговля":
        if not any(normalized(country)[:5] in text for country in company.countries):
            return 0
        if re.search(
            r"пошлин|санкц|огранич|тамож|услови\w*.{0,30}торгов|торгов\w*.{0,30}соглашен", focus
        ):
            return 2
        if re.search(r"экспорт|импорт|товарооборот|поставк", focus):
            activity_query = query.model_copy(update={"label": "деятельность компании"})
            return min(1, facet_strength(company, activity_query, text, focus=focus))
        return 0
    activity = activity_text(company)
    if re.search(r"ресторан|общественн\w*\s+питани", normalized(activity)) or (
        company.okved or ""
    ).startswith("56."):
        # Groceries, hotel stays and parcel delivery do not establish food-service relevance.
        # Shared words such as "продукты питания" must not become a specific match.
        direct = re.search(
            r"ресторан|общепит|\bкафе\b|кафетер|столов\w*|кейтеринг|доставк\w*.{0,35}(?:блюд|готов\w*\s+ед|питани)|(?:блюд|готов\w*\s+ед).{0,35}доставк",
            focus,
        )
        if direct:
            private_metrics = re.match(
                r"(?:за\s+\d+\s+месяцев\s+)?(?:оборот|выручк\w*|прибыл\w*|продаж\w*).*?(?:сервис|компани|сети)",
                focus,
            )
            return 0 if private_metrics else 3
        return (
            1
            if re.search(r"готов\w*\s+ед", focus) and re.search(r"спрос|рынок|продаж|расход", focus)
            else 0
        )
    words = re.findall(r"[а-яё]+", normalized(activity).split("кроме", 1)[0])
    specific = {word[:6] for word in words if len(word) >= 5 and word not in GENERIC_ACTIVITY}
    # Short inflected nouns otherwise disappear from the activity anchors.
    for root in ("рыб", "мяс", "нефт", "газ", "хлеб", "молок"):
        if any(word.startswith(root) for word in words):
            specific.add(root)
    # A government "programme" is not software; wholesale computers does not imply IT mortgages.
    if re.search(r"лизинг|сублизинг", normalized(activity)):
        if not re.search(r"лизинг|сублизинг", focus):
            return 0
        specific_match = True
        specific = {"лизинг", "сублизинг"}
    elif re.search(r"машин|оборудован|аппаратур|прибор", normalized(activity)):
        return (
            1
            if re.search(
                r"станк|оборудован|машиностро|производств\w*.{0,35}машин|поставк\w*.{0,35}машин",
                focus,
            )
            else 0
        )
    elif re.search(r"компьютер|программн\w*\s+обеспеч", normalized(activity)):
        specific_match = bool(re.search(r"компьютер|микросхем|сервер|программн\w*\s+обеспеч", text))
    elif "напитк" in normalized(activity):
        specific_match = "напитк" in re.sub(r"\bалкогольн\w*\s+напит\w*", "", text)
        specific = {"напитк"}
    elif re.search(r"фармацевт|лекарств", normalized(activity)):
        specific_match = bool(re.search(r"фармацевт|лекарств|аптек", text))
        specific = {"фармацевт", "лекарств", "аптек"}
    else:
        specific_match = any(word in text for word in specific)
    if specific_match:
        if any(word in focus for word in specific):
            return 3
        return (
            1
            if re.search(
                r"цен|спрос|производств|регулир|требован|торгов|издерж|постав|продаж|запрет|маркиров|лиценз",
                focus,
            )
            else 0
        )
    pattern = SECTOR_ANCHORS.get(company.sector or "")
    if company.sector == "it":
        pattern = r"программн\w*\s+обеспеч|цифров|информационн\w*\s+технолог|телеком|\bит\b"
    return 1 if pattern and re.search(pattern, focus) else 0


def facet_matches(company: CompanyRecord, query: ArticleQuery, text: str) -> bool:
    return facet_strength(company, query, text) > 0
