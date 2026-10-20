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


@dataclass(frozen=True)
class FollowUp:
    question: str
    answer: str
    evidence: Evidence | None = None


@dataclass(frozen=True)
class Insight:
    id: str
    title: str
    summary: str
    happened_at: str
    source_name: str
    impact_kind: str
    what_happened: str
    why_company: str
    impact: str
    bank_position: str | None
    bank_evidence: Evidence | None
    check_next: str | None
    limitations: str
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

IMPACT_LABELS = {
    "risk": "Риск",
    "opportunity": "Возможность",
    "watch": "Наблюдение",
}

_INSIGHTS = (
    Insight(
        id="rate",
        title="Ставка может изменить стоимость уже взятых кредитов",
        summary="У компании отмечен кредитный продукт. Для направления «{direction}» это вопрос стоимости долга, а не готовый расчёт расходов.",
        happened_at="17 октября 2026",
        source_name="Демо-источник",
        impact_kind="risk",
        what_happened="В демо-новости регулятор повысил ключевую ставку и допустил, что жёсткие условия сохранятся. Это пример факта: дата и ссылка на материал придут из ленты новостей.",
        why_company="Для «{team}» связь строится на признаке «кредитный продукт». Направление «{direction}» задаёт, какую часть вывода показывать первой.",
        impact="Возможный канал — стоимость финансирования. Размер долга и тип ставки в заглушке неизвестны, поэтому эффект в рублях не считается.",
        bank_position="Демо-фрагмент аналитики банка: жёсткая денежно-кредитная политика может дольше удерживать высокие ставки для корпоративных заёмщиков.",
        bank_evidence=Evidence("Обзор денежного рынка (демо)", "10 октября 2026", 4),
        check_next="Проверить, есть ли у компании плавающая ставка или ближайшее рефинансирование.",
        limitations="Нет суммы долга, графика погашения и условий договора. Без них нельзя утверждать рост расходов.",
        followups=(
            FollowUp(
                question="На сколько вырастут процентные расходы?",
                answer="Сумму посчитать нельзя: в профиле нет размера долга и типа ставки. Для «{direction}» полезнее сначала проверить условия действующих договоров.",
            ),
            FollowUp(
                question="На чём основана позиция банка?",
                answer="На демо-фрагменте обзора. После подключения поиска здесь будут название документа, страница и дата оценки.",
                evidence=Evidence("Обзор денежного рынка (демо)", "10 октября 2026", 4),
            ),
        ),
    ),
    Insight(
        id="duty",
        title="Пошлина может сдвинуть маржу экспортной выручки",
        summary="В профиле есть экспорт. Для «{direction}» важно, затронет ли пошлина основную выручку компании.",
        happened_at="12 октября 2026",
        source_name="Демо-источник",
        impact_kind="watch",
        what_happened="Демо-новость сообщает о пересмотре экспортной пошлины. Текст новости целиком появится из источника, сейчас это короткая заглушка факта.",
        why_company="«{team}» попадает в подборку из-за признака экспортной выручки. Без этого признака карточка не должна занимать место в приоритетных.",
        impact="Канал влияния — маржа экспортных продаж. Доля затронутой выручки в заглушке не задана, поэтому вывод остаётся качественным.",
        bank_position=None,
        bank_evidence=None,
        check_next="Уточнить, какая доля выручки «{team}» приходится на товар из новости.",
        limitations="Подходящая позиция банка в этой заглушке отсутствует. Общий комментарий не подписывается как мнение банка.",
        followups=(
            FollowUp(
                question="Почему нет цитаты из аналитики банка?",
                answer="Поиск ещё не подключён. Страница явно показывает отсутствие основания, а не заполняет блок выдуманным текстом.",
            ),
        ),
    ),
    Insight(
        id="esg",
        title="Новые требования к раскрытию пока не выглядят приоритетом",
        summary="Связь с профилем «{team}» не подтверждена. Карточка остаётся примером слабой релевантности и не должна вытеснять первые две.",
        happened_at="8 октября 2026",
        source_name="Демо-источник",
        impact_kind="opportunity",
        what_happened="Опубликован демо-проект требований к раскрытию. Для вёрстки достаточно факта, даты и источника.",
        why_company="Для «{team}» и направления «{direction}» подтверждённый канал влияния не найден. Это пример карточки, которую ранжирование позже может убрать из тройки.",
        impact="Возможность или риск появятся, только если профиль компании совпадёт с требованием. Сейчас канал не назван.",
        bank_position="В демо-материале есть общий комментарий о нефинансовой отчётности, без привязки к конкретной компании.",
        bank_evidence=Evidence("Комментарий по раскрытию (демо)", "1 октября 2026", 2),
        check_next=None,
        limitations="Неизвестно, распространяется ли проект на компанию. Карточка не превращает новость в рекомендацию что-то внедрять.",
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
    followups = tuple(
        FollowUp(
            question=followup.question,
            answer=_fill(followup.answer, team_name, direction_name),
            evidence=followup.evidence,
        )
        for followup in item.followups
    )
    return Insight(
        id=item.id,
        title=item.title,
        summary=_fill(item.summary, team_name, direction_name),
        happened_at=item.happened_at,
        source_name=item.source_name,
        impact_kind=item.impact_kind,
        what_happened=item.what_happened,
        why_company=_fill(item.why_company, team_name, direction_name),
        impact=item.impact,
        bank_position=item.bank_position,
        bank_evidence=item.bank_evidence,
        check_next=_fill(item.check_next, team_name, direction_name) if item.check_next else None,
        limitations=item.limitations,
        followups=followups,
    )
