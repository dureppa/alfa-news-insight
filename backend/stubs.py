"""Заглушки карточек.

Списки команд, новости и ответы агента сюда подставят другие участники.
JSON API читает только функции ниже: позже их тело можно заменить поиском и агентом.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Option:
    id: str
    name: str


@dataclass(frozen=True)
class Evidence:
    label: str
    published_at: str | None = None
    page: int | None = None
    url: str | None = None


@dataclass(frozen=True)
class FollowUp:
    question: str
    answer: str
    evidence: Evidence | None = None


@dataclass(frozen=True)
class Section:
    """Один блок разбора. id совпадает со слотом во frontend/src/protocol.ts."""

    id: str
    body: str | None
    evidence: Evidence | None = None


@dataclass(frozen=True)
class CardField:
    """Поле карточки. id совпадает со слотом cardSlots во frontend/src/protocol.ts."""

    id: str
    value: str


@dataclass(frozen=True)
class Insight:
    id: str
    fields: tuple[CardField, ...]
    sections: tuple[Section, ...]
    followups: tuple[FollowUp, ...]


TEAMS = (
    Option("team-1", "Команда 1"),
    Option("team-2", "Команда 2"),
)

DIRECTIONS = (
    Option("finance", "Финансы"),
    Option("management", "Руководство"),
    Option("risk", "Риски"),
)

def _card(impact_kind: str, happened_at: str, title: str, summary: str, source_name: str) -> tuple[CardField, ...]:
    return (
        CardField("impactKind", impact_kind),
        CardField("happenedAt", happened_at),
        CardField("title", title),
        CardField("summary", summary),
        CardField("sourceName", source_name),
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
        Section("whatHappened", what_happened),
        Section("whyCompany", why_company),
        Section("impact", impact),
        Section("bankPosition", bank_position, bank_evidence),
        Section("checkNext", check_next),
        Section("limitations", limitations),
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
            "Для «{team}» связь строится на признаке «кредитный продукт». Направление «{direction}» задаёт, какую часть вывода показывать первой.",
            "Возможный канал — стоимость финансирования. Размер долга и тип ставки в заглушке неизвестны, поэтому эффект в рублях не считается.",
            "Демо-фрагмент аналитики банка: жёсткая денежно-кредитная политика может дольше удерживать высокие ставки для корпоративных заёмщиков.",
            Evidence("Обзор денежного рынка (демо)", "10 октября 2026", 4, "/sources/money-market"),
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
                evidence=Evidence("Обзор денежного рынка (демо)", "10 октября 2026", 4, "/sources/money-market"),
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
            "«{team}» попадает в подборку из-за признака экспортной выручки. Без этого признака карточка не должна занимать место в приоритетных.",
            "Канал влияния — маржа экспортных продаж. Доля затронутой выручки в заглушке не задана, поэтому вывод остаётся качественным.",
            None,
            None,
            "Уточнить, какая доля выручки «{team}» приходится на товар из новости.",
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
            "Связь с профилем «{team}» не подтверждена. Карточка остаётся примером слабой релевантности и не должна вытеснять первые две.",
            "Демо-источник",
        ),
        sections=_sections(
            "Опубликован демо-проект требований к раскрытию. Для вёрстки достаточно факта, даты и источника.",
            "Для «{team}» и направления «{direction}» подтверждённый канал влияния не найден. Это пример карточки, которую ранжирование позже может убрать из тройки.",
            "Возможность или риск появятся, только если профиль компании совпадёт с требованием. Сейчас канал не назван.",
            "В демо-материале есть общий комментарий о нефинансовой отчётности, без привязки к конкретной компании.",
            Evidence("Комментарий по раскрытию (демо)", "1 октября 2026", 2, "/sources/disclosure"),
            None,
            "Неизвестно, распространяется ли проект на компанию. Карточка не превращает новость в рекомендацию что-то внедрять.",
        ),
        followups=(
            FollowUp(
                question="Нужно ли уже менять отчётность?",
                answer="По этой заглушке — нет. Сначала нужно подтвердить, что требование относится к «{team}».",
            ),
        ),
    ),
)


def teams() -> tuple[Option, ...]:
    return TEAMS


def directions() -> tuple[Option, ...]:
    return DIRECTIONS


def find_option(options: tuple[Option, ...], option_id: str) -> Option | None:
    for option in options:
        if option.id == option_id:
            return option
    return None


def _fill(text: str, team_name: str, direction_name: str) -> str:
    return text.replace("{team}", team_name).replace("{direction}", direction_name)


def list_insights(team_name: str, direction_name: str) -> list[Insight]:
    return [_personalize(item, team_name, direction_name) for item in _INSIGHTS[:3]]


def get_insight(insight_id: str, team_name: str, direction_name: str) -> Insight | None:
    for item in _INSIGHTS:
        if item.id == insight_id:
            return _personalize(item, team_name, direction_name)
    return None


def _personalize(item: Insight, team_name: str, direction_name: str) -> Insight:
    sections = tuple(
        Section(
            section.id,
            _fill(section.body, team_name, direction_name) if section.body else None,
            section.evidence,
        )
        for section in item.sections
    )
    followups = tuple(
        FollowUp(
            question=followup.question,
            answer=_fill(followup.answer, team_name, direction_name),
            evidence=followup.evidence,
        )
        for followup in item.followups
    )
    fields = tuple(CardField(field.id, _fill(field.value, team_name, direction_name)) for field in item.fields)
    return Insight(
        id=item.id,
        fields=fields,
        sections=sections,
        followups=followups,
    )
