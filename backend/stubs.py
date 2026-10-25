"""Заглушки карточек.

Новости и ответы агента сюда подставят другие участники.
JSON API читает только функции ниже: позже их тело можно заменить поиском и агентом.
"""

from backend.models import (
    CardField,
    CompanySearchOut,
    Evidence,
    FollowUp,
    Insight,
    Option,
    Section,
    SourceDocument,
)

DIRECTIONS = (
    Option(id="finance", name="Финансы"),
    Option(id="management", name="Руководство"),
    Option(id="risk", name="Риски"),
)


def _stub(
    insight_id: str,
    impact_kind: str,
    happened_at: str,
    title: str,
    summary: str,
    fact: str,
    why_company: str,
    hypothesis: str,
    check_next: str | None,
    limitations: str,
    source_name: str = "Демо-источник",
) -> Insight:
    return Insight(
        id=insight_id,
        fields=_card(impact_kind, happened_at, title, summary, source_name),
        sections=_sections(
            fact,
            why_company,
            hypothesis,
            None,
            None,
            check_next,
            limitations,
        ),
        followups=(),
    )


def _card(
    impact_kind: str, happened_at: str, title: str, summary: str, source_name: str
) -> tuple[CardField, ...]:
    return (
        CardField(id="impactKind", value=impact_kind),
        CardField(id="happenedAt", value=happened_at),
        CardField(id="title", value=title),
        CardField(id="summary", value=summary),
        CardField(id="sourceName", value=source_name),
    )


def _sections(
    what_happened: str,
    why_company: str,
    impact: str,
    bank_position: str | None,
    bank_evidence: Evidence | None,
    check_next: str | None,
    limitations: str,
) -> tuple[Section, ...]:
    return (
        Section(id="whatHappened", body=what_happened),
        Section(id="whyCompany", body=why_company),
        Section(id="impact", body=impact),
        Section(id="bankPosition", body=bank_position, evidence=bank_evidence),
        Section(id="checkNext", body=check_next),
        Section(id="limitations", body=limitations),
    )


_INSIGHTS = (
    Insight(
        id="rate",
        fields=_card(
            "risk",
            "17 октября 2026",
            "Ставка может изменить стоимость уже взятых кредитов",
            "У компании отмечен кредитный продукт. Для направления «{direction}» это вопрос стоимости долга, а не готовый расчёт расходов.",
            "Демо-источник",
        ),
        sections=_sections(
            "В демо-новости регулятор повысил ключевую ставку и допустил, что жёсткие условия сохранятся. Это пример факта: дата и ссылка на материал придут из ленты новостей.",
            "Связь с компанией строится на признаке «кредитный продукт». Направление «{direction}» задаёт, какую часть вывода показывать первой.",
            "Возможный канал — стоимость финансирования. Размер долга и тип ставки в заглушке неизвестны, поэтому эффект в рублях не считается.",
            "Демо-фрагмент аналитики банка: жёсткая денежно-кредитная политика может дольше удерживать высокие ставки для корпоративных заёмщиков.",
            Evidence(
                label="Обзор денежного рынка (демо)",
                published_at="10 октября 2026",
                page=4,
                url="/sources/money-market",
            ),
            "Проверить, есть ли у компании плавающая ставка или ближайшее рефинансирование.",
            "Нет суммы долга, графика погашения и условий договора. Без них нельзя утверждать рост расходов.",
        ),
        followups=(
            FollowUp(
                question="На сколько вырастут процентные расходы?",
                answer="Сумму посчитать нельзя: в профиле нет размера долга и типа ставки. Для «{direction}» полезнее сначала проверить условия действующих договоров.",
            ),
            FollowUp(
                question="На чём основана позиция банка?",
                answer="На демо-фрагменте обзора. После подключения поиска здесь будут название документа, страница и дата оценки.",
                evidence=Evidence(
                    label="Обзор денежного рынка (демо)",
                    published_at="10 октября 2026",
                    page=4,
                    url="/sources/money-market",
                ),
            ),
        ),
    ),
    Insight(
        id="duty",
        fields=_card(
            "watch",
            "12 октября 2026",
            "Пошлина может сдвинуть маржу экспортной выручки",
            "В профиле есть экспорт. Для «{direction}» важно, затронет ли пошлина основную выручку компании.",
            "Демо-источник",
        ),
        sections=_sections(
            "Демо-новость сообщает о пересмотре экспортной пошлины. Текст новости целиком появится из источника, сейчас это короткая заглушка факта.",
            "Компания попадает в подборку из-за признака экспортной выручки. Без этого признака карточка не должна занимать место в приоритетных.",
            "Канал влияния — маржа экспортных продаж. Доля затронутой выручки в заглушке не задана, поэтому вывод остаётся качественным.",
            None,
            None,
            "Уточнить, какая доля выручки компании приходится на товар из новости.",
            "Подходящая позиция банка в этой заглушке отсутствует. Общий комментарий не подписывается как мнение банка.",
        ),
        followups=(
            FollowUp(
                question="Почему нет цитаты из аналитики банка?",
                answer="Поиск ещё не подключён. Страница явно показывает отсутствие основания, а не заполняет блок выдуманным текстом.",
            ),
        ),
    ),
    Insight(
        id="esg",
        fields=_card(
            "opportunity",
            "8 октября 2026",
            "Новые требования к раскрытию пока не выглядят приоритетом",
            "Связь с профилем компании не подтверждена. Карточка остаётся примером слабой релевантности и не должна вытеснять первые две.",
            "Демо-источник",
        ),
        sections=_sections(
            "Опубликован демо-проект требований к раскрытию. Для вёрстки достаточно факта, даты и источника.",
            "Для компании и направления «{direction}» подтверждённый канал влияния не найден. Это пример карточки, которую ранжирование позже может убрать из тройки.",
            "Возможность или риск появятся, только если профиль компании совпадёт с требованием. Сейчас канал не назван.",
            "В демо-материале есть общий комментарий о нефинансовой отчётности, без привязки к конкретной компании.",
            Evidence(
                label="Комментарий по раскрытию (демо)",
                published_at="1 октября 2026",
                page=2,
                url="/sources/disclosure",
            ),
            None,
            "Неизвестно, распространяется ли проект на компанию. Карточка не превращает новость в рекомендацию что-то внедрять.",
        ),
        followups=(
            FollowUp(
                question="Нужно ли уже менять отчётность?",
                answer="По этой заглушке — нет. Сначала нужно подтвердить, что требование относится к компании.",
            ),
        ),
    ),
    _stub(
        "liquidity",
        "watch",
        "5 октября 2026",
        "Кассовый разрыв может сдвинуть платежи поставщикам",
        "Для направления «{direction}» важен ближайший календарь платежей, а не общий остаток на счёте.",
        "Демо-новость говорит о сжатии ликвидности у компаний с коротким циклом оплаты. Это пример факта без названия конкретной компании.",
        "Карточка попадает в ленту, если у компании есть регулярные платежи поставщикам. Размер разрыва в заглушке не задан.",
        "Возможный канал — сдвиг даты платежа. Считать штраф или упущенную скидку по этой заглушке нельзя.",
        "Сверить даты ближайших платежей и остаток, из которого их можно закрыть.",
        "Нет платёжного календаря и остатка. Позиция банка для этой заглушки не задана.",
    ),
    _stub(
        "fx",
        "risk",
        "2 октября 2026",
        "Курс может изменить стоимость импортных закупок",
        "Для «{direction}» это вопрос валютной части закупок, а не прогноз курса.",
        "Демо-новость отмечает движение курса. Конкретный прогноз и торговая идея здесь не формулируются.",
        "Связь с компанией есть только если в профиле отмечены импортные закупки. Доля валюты в закупках не задана.",
        "Канал — стоимость следующей закупки. Эффект в рублях без объёма закупки не считается.",
        "Проверить, есть ли у компании валютная часть закупок и когда ближайшая оплата.",
        "Нет объёма закупок и валюты договора. Это не рекомендация покупать или продавать валюту.",
    ),
    _stub(
        "tender",
        "opportunity",
        "28 сентября 2026",
        "Новый конкурс может добавить выручку по контракту",
        "Для направления «{direction}» новость имеет смысл, только если компания участвует в таких контрактах.",
        "Опубликован демо-конкурс. Заказчик и сумма в заглушке не названы.",
        "Карточка не привязана к конкретной компании. Без признака контрактной выручки это слабый пример.",
        "Возможность — дополнительная выручка. Вероятность победы и маржа контракта неизвестны.",
        "Уточнить, подаёт ли компания заявки на похожие конкурсы.",
        "Нет заказчика, суммы и срока. Карточка не предлагает участвовать в конкурсе.",
    ),
    _stub(
        "energy",
        "risk",
        "24 сентября 2026",
        "Тариф на электроэнергию может поднять себестоимость",
        "Для «{direction}» важно, насколько производство зависит от электроэнергии.",
        "Демо-новость сообщает о пересмотре тарифа. Новый тариф и регион в заглушке не указаны.",
        "Связь строится на признаке энергоёмкого производства. Доля энергии в себестоимости не задана.",
        "Канал — себестоимость выпуска. Без доли энергии эффект остаётся качественным.",
        "Проверить долю электроэнергии в себестоимости и срок действующего договора.",
        "Нет тарифа, региона и объёма потребления. Позиция банка не подставляется.",
    ),
    _stub(
        "payroll",
        "watch",
        "20 сентября 2026",
        "Сдвиг выплат может затронуть календарь зарплат",
        "Для направления «{direction}» это вопрос ближайших выплат, а не фонда оплаты целиком.",
        "Демо-новость говорит о переносе расчётных дат. Число сотрудников и фонд оплаты не заданы.",
        "Карточка уместна, если у компании есть регулярный фонд оплаты. Сам фонд в заглушке пустой.",
        "Возможное влияние — кассовый день выплат. Считать нехватку денег без календаря нельзя.",
        "Сверить дату ближайшей выплаты и остаток на этот день.",
        "Нет фонда оплаты и дат. Это не вывод о задержке зарплаты в конкретной компании.",
    ),
    _stub(
        "logistics",
        "watch",
        "16 сентября 2026",
        "Задержка поставки может сдвинуть отгрузку клиентам",
        "Для «{direction}» новость важна, если компания ждёт входящую поставку под свою отгрузку.",
        "Демо-новость описывает сбой на маршруте. Маршрут, товар и срок задержки не названы.",
        "Связь с компанией не подтверждена: в заглушке нет признака зависимости от этого маршрута.",
        "Канал — срок отгрузки клиенту. Штраф за просрочку без договора не считается.",
        "Уточнить, есть ли у компании поставка на этом маршруте и штраф за срыв срока.",
        "Нет маршрута, товара и договора. Позиция банка для этой заглушки отсутствует.",
    ),
    _stub(
        "coverage",
        "opportunity",
        "11 сентября 2026",
        "Пересмотр страхового покрытия пока не выглядит срочным",
        "Для направления «{direction}» карточка остаётся слабой, пока не ясно, какое покрытие есть у компании.",
        "Демо-новость обсуждает условия страхования имущества. Страховщик и тариф не названы.",
        "Подтверждённого канала для конкретной компании нет. Это ещё один пример низкой релевантности.",
        "Возможность появится, только если покрытие компании пересечётся с условием из новости.",
        None,
        "Неизвестно, есть ли у компании такой договор. Карточка не предлагает покупать страхование.",
    ),
)


SOURCES = (
    SourceDocument(
        id="money-market",
        title="Обзор денежного рынка (демо)",
        published_at="10 октября 2026",
        page=4,
        excerpt=(
            "Жёсткая денежно-кредитная политика может дольше удерживать высокие ставки "
            "для корпоративных заёмщиков."
        ),
    ),
    SourceDocument(
        id="disclosure",
        title="Комментарий по раскрытию (демо)",
        published_at="1 октября 2026",
        page=2,
        excerpt="Общий комментарий о нефинансовой отчётности, без привязки к конкретной компании.",
    ),
)


def get_source(source_id: str) -> SourceDocument | None:
    for item in SOURCES:
        if item.id == source_id:
            return item
    return None


PLACEHOLDER_COMPANIES = tuple((f"company-{index}", f"Компания {index}") for index in range(1, 9))


def search_companies(_query: str) -> CompanySearchOut:
    return CompanySearchOut(ready=False)


def placeholder_company(name: str) -> tuple[str, str] | None:
    cleaned = name.strip().casefold()
    for company_id, company_name in PLACEHOLDER_COMPANIES:
        if company_name.casefold() == cleaned:
            return company_id, company_name
    return None


def directions() -> tuple[Option, ...]:
    return DIRECTIONS


def find_option(options: tuple[Option, ...], option_id: str) -> Option | None:
    for option in options:
        if option.id == option_id:
            return option
    return None


def _fill(text: str, direction_name: str) -> str:
    return text.replace("{direction}", direction_name)


# Короткие карточки выдаются порциями. Демонстрационный набор содержит десять.
FEED_PAGE_SIZE = 10


def slice_feed(items: list[Insight], cursor: str) -> tuple[list[Insight], str | None] | None:
    start = 0
    if cursor:
        found = next((index for index, item in enumerate(items) if item.id == cursor), None)
        if found is None:
            return None
        start = found + 1
    page = items[start : start + FEED_PAGE_SIZE]
    next_cursor = page[-1].id if page and start + len(page) < len(items) else None
    return page, next_cursor


_MONTHS = {
    "января": 1,
    "февраля": 2,
    "марта": 3,
    "апреля": 4,
    "мая": 5,
    "июня": 6,
    "июля": 7,
    "августа": 8,
    "сентября": 9,
    "октября": 10,
    "ноября": 11,
    "декабря": 12,
}


def _happened_key(item: Insight) -> tuple[int, int, int, str]:
    raw = next((field.value for field in item.fields if field.id == "happenedAt"), "")
    parts = raw.split()
    if len(parts) == 3 and parts[0].isdigit() and parts[2].isdigit() and parts[1] in _MONTHS:
        return (int(parts[2]), _MONTHS[parts[1]], int(parts[0]), item.id)
    return (9999, 12, 31, item.id)


def insight_page(
    direction_name: str, cursor: str, *, newest: bool = False
) -> tuple[list[Insight], str | None] | None:
    items = [_personalize(item, direction_name) for item in _INSIGHTS]
    if newest:
        items = sorted(items, key=_happened_key, reverse=True)
    return slice_feed(items, cursor)


def explain_fragment(fragment: str) -> str:
    """Заглушка, пока агент разбора не подключён. Это не позиция банка."""

    return (
        "Агент разбора ещё не подключён. "
        f"Когда он появится, здесь будет объяснение фрагмента «{fragment}» простыми словами. "
        "Это не позиция банка."
    )


def get_insight(insight_id: str, direction_name: str) -> Insight | None:
    for item in _INSIGHTS:
        if item.id == insight_id:
            return _personalize(item, direction_name)
    return None


def _personalize(item: Insight, direction_name: str) -> Insight:
    sections = tuple(
        Section(
            id=section.id,
            body=_fill(section.body, direction_name) if section.body else None,
            evidence=section.evidence,
        )
        for section in item.sections
    )
    followups = tuple(
        FollowUp(
            question=followup.question,
            answer=_fill(followup.answer, direction_name),
            evidence=followup.evidence,
        )
        for followup in item.followups
    )
    fields = tuple(
        CardField(id=field.id, value=_fill(field.value, direction_name)) for field in item.fields
    )
    return Insight(
        id=item.id,
        fields=fields,
        sections=sections,
        followups=followups,
    )
