"""Conservative lexical anchors before semantic ranking; not evidence of impact."""

import re

from recommendations.article_models import ArticleQuery
from recommendations.models import CompanyRecord

FILTER_VERSION = "facet-anchors-v2"
FINANCING = r"ключев\w*\s+ставк|ставк\w*.{0,100}кредит|кредит\w*.{0,100}ставк|лизинг|денежно.кредитн|\bдкп\b|стоимост\w*.{0,60}заимств"
DEPOSITS = r"депозит|вклад|ключев\w*\s+ставк|денежно.кредитн|\bдкп\b"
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
}


def facet_matches(company: CompanyRecord, query: ArticleQuery, text: str) -> bool:
    """Require a source topic in addition to a high E5 score for the known company facet."""
    text = " ".join(text.casefold().replace("ё", "е").split())
    if query.label == "финансирование":
        return bool(re.search(FINANCING, text))
    if query.label == "размещение средств":
        return bool(re.search(DEPOSITS, text))
    if query.label == "валютные условия":
        return bool(re.search(r"валют|рубл|доллар|юан|евро", text)) and bool(
            re.search(r"курс|укреп|ослаб|подорож|подешев|валютн\w*\s+рын", text)
        )
    if query.label == "внешняя торговля":
        return bool(re.search(r"пошлин|санкц|огранич|экспорт|импорт|торгов", text)) and any(
            country.casefold().replace("ё", "е")[:5] in text for country in company.countries
        )
    activity = next(
        (
            f.text.partition(": ")[2]
            for f in company.profile.facts
            if f.id.endswith(":MAINOKVED_NAME")
        ),
        "",
    )
    words = re.findall(r"[а-яё]+", activity.casefold().replace("ё", "е"))
    specific = {word[:6] for word in words if len(word) >= 5 and word not in GENERIC_ACTIVITY}
    # Short inflected nouns otherwise disappear from the activity anchors.
    for root in ("рыб", "мяс", "нефт", "газ", "хлеб", "молок"):
        if any(word.startswith(root) for word in words):
            specific.add(root)
    pattern = SECTOR_ANCHORS.get(company.sector or "")
    return any(word in text for word in specific) or bool(pattern and re.search(pattern, text))
