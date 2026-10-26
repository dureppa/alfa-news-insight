import asyncio

import pytest

from agent.contracts import AudienceRole
from recommendations.article_filters import facet_strength
from recommendations.article_recommendations import article_queries
from recommendations.models import CompanyRecord
from recommendations.pipeline import PipelineSettings, prepare_cycle
from recommendations.tests.conftest import NOW, article, company
from recommendations.tests.test_article_service import article_setup


def retail(**flags: str) -> CompanyRecord:
    return company(
        **{
            "MAINOKVED_CODE": "47.25",
            "MAINOKVED_NAME": "Торговля розничная напитками в специализированных магазинах",
            "CL_PRODUCT_LOA_MARK": "0.0",
            "FTS_FLAG": "0.0",
            "FTS_COUNTRY_NAME": "",
            **flags,
        }
    )


@pytest.mark.parametrize(
    "flag,label,positive,negative",
    [
        (
            "CL_PRODUCT_ZPP_MARK",
            "зарплатные расходы",
            "В России изменится МРОТ для работодателей.",
            "АвтоВАЗ сообщил о росте зарплат.",
        ),
        (
            "CL_PRODUCT_RKO_MARK",
            "расчеты бизнеса",
            "В России изменились тарифы эквайринга для бизнеса.",
            "Изменился курс акций компании.",
        ),
        (
            "CL_PRODUCT_GAR_MARK",
            "гарантии",
            "Изменились банковские гарантии для бизнеса.",
            "Гарантировано хорошее настроение.",
        ),
        (
            "FACTORING_MARK",
            "факторинг",
            "Новые условия факторинга предприятий.",
            "Расчет себестоимости производства.",
        ),
    ],
)
def test_product_channels_require_positive_facts_and_specific_source_topics(
    flag: str,
    label: str,
    positive: str,
    negative: str,
) -> None:
    enabled = retail(**{flag: "1.0"})
    query = next(q for q in article_queries(enabled) if q.label == label)
    assert any(f.endswith(":" + flag) for f in query.company_fact_ids)
    assert facet_strength(enabled, query, positive) == 2
    assert facet_strength(enabled, query, negative) == 0
    assert label not in {q.label for q in article_queries(retail(**{flag: "0.0"}))}
    assert label not in {q.label for q in article_queries(retail(**{flag: ""}))}


def test_retail_scope_covers_general_rules_but_not_unrelated_foreign_and_market_news() -> None:
    record = retail(CL_PRODUCT_ZPP_MARK="1.0")
    queries = {q.label: q for q in article_queries(record)}
    activity = queries["деятельность компании"]
    assert facet_strength(record, activity, "В России обновлены правила розничной торговли.") == 1
    assert facet_strength(record, activity, "В России выросли цены производителей напитков.") == 3
    assert facet_strength(record, activity, "В России магазины меняют кассовое оборудование.") == 1
    for text in (
        "Розничные продажи в США выросли на 4%.",
        "Индексы МосБиржи и РТС выросли. В магазинах изменились цены напитков.",
        "Обсуждают распределение налога на прибыль маркетплейсов между регионами.",
    ):
        assert facet_strength(record, activity, text) == 0
    assert (
        facet_strength(
            record, queries["условия бизнеса"], "В России предложены изменения НДС для предприятий."
        )
        == 1
    )
    assert (
        facet_strength(
            record, queries["условия бизнеса"], "В России обсуждают налог на сверхдоходы компаний."
        )
        == 0
    )
    assert facet_strength(record, queries["зарплатные расходы"], "В США повышен МРОТ.") == 0


def test_software_profile_does_not_match_fish_programmes_or_employee_mortgages() -> None:
    record = company(
        MAINOKVED_CODE="46.51",
        MAINOKVED_NAME="Торговля оптовая компьютерами и программным обеспечением",
    )
    query = next(q for q in article_queries(record) if q.label == "деятельность компании")
    assert facet_strength(record, query, "В России обновлены правила поставки компьютеров.") == 3
    assert facet_strength(record, query, "Продлена программа поддержки рыбной отрасли.") == 0
    assert facet_strength(record, query, "В России завершат программу льготной ИТ-ипотеки.") == 0


def test_full_article_can_supply_a_topic_missing_from_the_preview_and_role_cannot_add_it() -> None:
    repo, _, service = article_setup(0)
    repo.companies["U_UNIT"] = retail(CL_PRODUCT_ZPP_MARK="1.0")
    body = (
        "В России обсуждают новые правила оплаты труда. "
        + "Подробности обсуждения. " * 40
        + "Установлен новый МРОТ."
    )
    saved = article(body)
    repo.save_article(saved)
    asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    assert "МРОТ" not in repo.get_card(saved.source.source_id).card.preview
    result = service.recommend_articles("U_UNIT", "finance", as_of=NOW)
    assert len(result.articles) == 1
    assert result.articles[0].connection_strength == 1
    assert "зарплатные расходы" in result.articles[0].matched_facets
    assert any(f.endswith(":CL_PRODUCT_ZPP_MARK") for f in result.articles[0].company_fact_ids)
    repo.companies["U_UNIT"] = retail()
    assert not service.recommend_articles("U_UNIT", "finance", as_of=NOW).articles


def test_specific_activity_precedes_macro_and_roles_prioritize_within_the_same_scope() -> None:
    repo, _, service = article_setup(0)
    repo.companies["U_UNIT"] = retail(CL_PRODUCT_LOA_MARK="1.0")
    texts = (
        "Банк России сохранил ключевую ставку на уровне 14%.",
        "Спрос на напитки растет.",
        "В России предложен новый налог на напитки.",
        "В России введены ограничения продажи напитков.",
        "Футбол: результаты матча.",
    )
    ids = {}
    for i, text in enumerate(texts):
        item = article(text, url=f"https://www.interfax.ru/business/{i}")
        item = item.model_copy(update={"source": item.source.model_copy(update={"title": text})})
        repo.save_article(item)
        ids[text] = item.source.source_id
    asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    roles: dict[AudienceRole, str] = {"finance": texts[2], "management": texts[1], "risk": texts[3]}
    for role, first in roles.items():
        result = service.recommend_articles("U_UNIT", role, as_of=NOW)
        assert result.articles[0].source_id == ids[first]
        assert result.articles[0].connection_strength == 3
        assert result.articles[-1].source_id == ids[texts[0]]
        assert ids[texts[-1]] not in {x.source_id for x in result.articles}


def test_financing_does_not_use_household_deposits_and_foreign_scope_needs_a_known_link() -> None:
    record = retail(CL_PRODUCT_DEP_MARK="1.0")
    deposit = next(q for q in article_queries(record) if q.label == "размещение средств")
    assert (
        facet_strength(
            record, deposit, "Мониторинг ставок. Банки привлекают вклады физических лиц."
        )
        == 0
    )
    connected = company(FTS_FLAG="1.0", FTS_COUNTRY_NAME="КИТАЙ")
    trade = next(q for q in article_queries(connected) if q.label == "внешняя торговля")
    assert facet_strength(connected, trade, "Китай изменил импортные пошлины.") == 2
    assert facet_strength(connected, trade, "США изменили импортные пошлины.") == 0


def test_incidental_body_mentions_do_not_create_primary_business_topics() -> None:
    record = retail(CL_PRODUCT_ZPP_MARK="1.0")
    queries = {q.label: q for q in article_queries(record)}
    assert (
        facet_strength(
            record,
            queries["зарплатные расходы"],
            "Ключевая ставка не изменилась. Обсуждался также МРОТ.",
            focus="Ключевая ставка не изменилась.",
        )
        == 0
    )
    assert (
        facet_strength(
            record,
            queries["условия бизнеса"],
            "Курс рубля вырос. Обсуждались налоговые поправки для компаний.",
            focus="Курс рубля вырос.",
        )
        == 0
    )
    assert (
        facet_strength(
            record,
            queries["деятельность компании"],
            "Курс рубля вырос. Цены напитков изменились.",
            focus="Курс рубля вырос.",
        )
        == 0
    )
    assert (
        facet_strength(
            record, queries["деятельность компании"], "Россия увеличила экспорт напитков в Сирию."
        )
        == 0
    )
    computer = company(
        MAINOKVED_CODE="46.51",
        MAINOKVED_NAME="Торговля оптовая компьютерами и программным обеспечением",
    )
    cost = next(q for q in article_queries(computer) if q.label == "условия бизнеса")
    assert (
        facet_strength(
            computer,
            cost,
            "Программу льготной ИТ-ипотеки могут завершить досрочно. Изменятся налоговые правила для компаний.",
        )
        == 0
    )
    leasing = company(
        MAINOKVED_CODE="64.91",
        MAINOKVED_NAME="Деятельность по финансовой аренде (лизингу), кроме племенных животных",
    )
    activity = next(q for q in article_queries(leasing) if q.label == "деятельность компании")
    assert facet_strength(leasing, activity, "Изменилось финансирование рыбной программы.") == 0


def test_deposit_provider_name_and_other_sector_benefits_do_not_create_exposure() -> None:
    record = retail(CL_PRODUCT_DEP_MARK="1.0", CL_PRODUCT_LOA_MARK="1.0")
    queries = {q.label: q for q in article_queries(record)}
    assert (
        facet_strength(
            record,
            queries["размещение средств"],
            "Ставки по вкладам физических лиц. Исследование представила компания Финуслуги.",
        )
        == 0
    )
    assert (
        facet_strength(
            record,
            queries["размещение средств"],
            "Средняя максимальная ставка по вкладам топ-10 банков РФ осталась прежней.",
        )
        == 0
    )
    assert (
        facet_strength(
            record,
            queries["финансирование"],
            "Льготные кредитные ставки для железнодорожной отрасли.",
        )
        == 0
    )
    assert (
        facet_strength(
            record,
            queries["условия бизнеса"],
            "Рубль в пятницу вырос. Изменение ставок и уплата налогов российскими компаниями.",
        )
        == 0
    )
    assert (
        facet_strength(
            record,
            queries["деятельность компании"],
            "Рост цен на мясо ускорился. В 2025 году алкогольные напитки подорожали.",
            focus="Рост цен на мясо ускорился.",
        )
        == 0
    )
    trade_company = company(FTS_FLAG="1.0", FTS_COUNTRY_NAME="КИТАЙ")
    trade = next(q for q in article_queries(trade_company) if q.label == "внешняя торговля")
    assert (
        facet_strength(trade_company, trade, "Производитель вина нарастил экспорт вина в Китай.")
        == 0
    )


def test_restaurant_scope_does_not_promote_grocery_words_or_related_story() -> None:
    record = company(
        MAINOKVED_CODE="56.10",
        MAINOKVED_NAME="Деятельность ресторанов и услуги по доставке продуктов питания",
    )
    query = next(q for q in article_queries(record) if q.label == "деятельность компании")
    headline = "«ВкусВилл»: россияне стали чаще приобретать продукты для поддержки иммунитета"
    body = (
        headline
        + "\nПродажи продуктов сети выросли.\nСоседняя статья: доставка готовой еды и ресторан."
    )
    assert facet_strength(record, query, body, focus=headline) == 0
    assert (
        facet_strength(
            record, query, "Рост спроса на услуги отелей", focus="Рост спроса на услуги отелей"
        )
        == 0
    )
    assert (
        facet_strength(record, query, "Доставка посылок выросла", focus="Доставка посылок выросла")
        == 0
    )
    assert (
        facet_strength(
            record,
            query,
            "Для ресторанов изменены правила работы",
            focus="Для ресторанов изменены правила работы",
        )
        == 3
    )
    assert (
        facet_strength(
            record, query, "Рынок готовой еды: рост спроса", focus="Рынок готовой еды: рост спроса"
        )
        == 1
    )


def test_payroll_is_not_created_by_tax_list_inside_currency_report() -> None:
    record = retail(CL_PRODUCT_ZPP_MARK="1.0")
    query = next(q for q in article_queries(record) if q.label == "зарплатные расходы")
    focus = "Рубль утром растет к юаню. Экспортеры перечислят НДФЛ и страховые взносы."
    assert facet_strength(record, query, focus, focus=focus) == 0


def test_roundups_and_marketplace_operator_tax_news_are_not_restaurant_recommendations() -> None:
    record = company(
        MAINOKVED_CODE="56.10",
        MAINOKVED_NAME="Деятельность ресторанов и услуги по доставке продуктов питания",
    )
    queries = {q.label: q for q in article_queries(record)}
    roundup = "Дайджест недели: новая касса для ресторанов, фондовый рынок и погода"
    assert all(facet_strength(record, q, roundup, focus=roundup) == 0 for q in queries.values())
    operators = "Wildberries возразил против передачи маркетплейсам функций налогового контроля"
    assert facet_strength(record, queries["условия бизнеса"], operators, focus=operators) == 0
    seller_focus = operators + " В компании сослались на продавцов и их налоговые обязанности."
    assert facet_strength(record, queries["условия бизнеса"], seller_focus, focus=seller_focus) == 0


def test_named_delivery_service_revenue_does_not_prove_restaurant_effect() -> None:
    record = company(
        MAINOKVED_CODE="56.10",
        MAINOKVED_NAME="Деятельность ресторанов и услуги по доставке продуктов питания",
    )
    query = next(q for q in article_queries(record) if q.label == "деятельность компании")
    focus = "За 9 месяцев оборот сервиса доставки сети вырос. Заказы принимаются из ресторанов."
    assert facet_strength(record, query, focus, focus=focus) == 0
    sector = "В России вырос оборот ресторанного рынка"
    assert facet_strength(record, query, sector, focus=sector) == 3
