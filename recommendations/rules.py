"""Versioned matching and role preferences. These values are ordering, not probabilities."""

from agent.contracts import AgentModel, AudienceRole
from recommendations.evidence import has_currency_rate_evidence
from recommendations.models import Channel, CompanyRecord, RelevanceReason, StoredEvent

RULES_VERSION = "company-role-v3-fx-evidence"


class Rule(AgentModel):
    id: str
    channel: Channel
    field: str | None = None
    strength: int = 3
    explanation: str
    # Tuple order: management, finance, risk.
    priorities: tuple[int, int, int]


RULES = (
    Rule(
        id="rate.loan",
        channel="financing",
        field="CL_PRODUCT_LOA_MARK",
        explanation="В наборе отмечен кредитный продукт: событие относится к условиям финансирования; параметры долга неизвестны.",
        priorities=(2, 3, 2),
    ),
    Rule(
        id="rate.leasing",
        channel="financing",
        field="CL_PRODUCT_LEA_MARK",
        explanation="В наборе отмечен лизинг: стоит проверить применимость изменения условий финансирования.",
        priorities=(2, 3, 2),
    ),
    Rule(
        id="rate.deposit",
        channel="liquidity",
        field="CL_PRODUCT_DEP_MARK",
        explanation="В наборе отмечен депозитный продукт: событие относится к условиям размещения средств.",
        priorities=(1, 3, 1),
    ),
    Rule(
        id="fx.fts",
        channel="currency",
        field="FTS_FLAG",
        explanation="Есть сведения ФТС: валютное событие может быть значимо; валюта и направление операций неизвестны.",
        priorities=(2, 3, 2),
    ),
    Rule(
        id="trade.fts",
        channel="trade",
        field="FTS_FLAG",
        explanation="В сведениях ФТС есть затронутая страна; направление торговли и применимость ограничения требуют проверки.",
        priorities=(2, 2, 3),
    ),
    Rule(
        id="industry.strategy",
        channel="strategy",
        explanation="Затронутая деятельность соответствует основному ОКВЭД компании: событие важно для стратегической оценки.",
        priorities=(3, 1, 2),
    ),
    Rule(
        id="industry.compliance",
        channel="compliance",
        explanation="Регулирование относится к деятельности основного ОКВЭД компании; необходимо проверить условия применимости.",
        priorities=(2, 2, 3),
    ),
)
TOPIC_CHANNELS = {
    "interest_rate": {"financing", "liquidity"},
    "fx": {"currency"},
    "trade_restriction": {"trade"},
    "industry_regulation": {"strategy", "compliance"},
}
ROLE_NAMES = {"management": "Руководство", "finance": "Финансы", "risk": "Риски"}


def match_rules(
    company: CompanyRecord, event: StoredEvent, role: AudienceRole | None
) -> tuple[int, int, tuple[RelevanceReason, ...], tuple[RelevanceReason, ...]]:
    reasons: list[RelevanceReason] = []
    role_reasons: list[RelevanceReason] = []
    strength = priority = 0
    details = event.details
    # Previously materialized events must also pass the current semantic type gate.
    if details.topic == "fx" and not has_currency_rate_evidence(details):
        return 0, 0, (), ()
    if details.scope == "retail":
        return 0, 0, (), ()
    # Anonymized profiles cannot establish a relationship to a named entity.
    if details.coverage in {"unknown", "named_entities"}:
        return 0, 0, (), ()
    if details.coverage == "sector" and company.sector not in {
        tag.value for tag in details.sectors
    }:
        return 0, 0, (), ()
    event_ids = tuple(fact.id for fact in event.context.facts)
    for rule in RULES:
        if (
            rule.channel not in details.channels
            or rule.channel not in TOPIC_CHANNELS[details.topic]
        ):
            continue
        fields: tuple[str, ...]
        if rule.field is not None:
            if company.flags.get(rule.field) is not True:
                continue
            fields = (rule.field,)
            if rule.id == "trade.fts":
                if not set(company.countries).intersection(tag.value for tag in details.countries):
                    continue
                fields += ("FTS_COUNTRY_NAME",)
        else:
            if company.sector is None or company.sector not in {
                tag.value for tag in details.sectors
            }:
                continue
            fields = ("MAINOKVED_CODE", "MAINOKVED_NAME")
        company_ids = tuple(
            fact.id
            for fact in company.profile.facts
            if any(fact.id.endswith(":" + field) for field in fields)
        )
        if not company_ids:
            continue
        text = rule.explanation
        if details.status == "forecast":
            text = "Это прогноз, а не состоявшееся изменение. " + text
        elif details.status == "announced":
            text = "Мера объявлена; наступление последствий не подтверждено. " + text
        reasons.append(
            RelevanceReason(
                rule_id=f"{RULES_VERSION}:{rule.id}",
                text=text,
                company_fact_ids=company_ids,
                event_fact_ids=event_ids,
            )
        )
        strength = max(strength, rule.strength)
        if role is not None:
            value = rule.priorities[("management", "finance", "risk").index(role)]
            priority = max(priority, value)
            role_reasons.append(
                RelevanceReason(
                    rule_id=f"{RULES_VERSION}:{rule.id}:role:{role}",
                    text=f"{ROLE_NAMES[role]}: приоритет {value}/3 по каналу «{rule.channel}»; это предпочтение аудитории, не дополнительный факт о компании.",
                    company_fact_ids=company_ids,
                    event_fact_ids=event_ids,
                )
            )
    return strength, priority, tuple(reasons), tuple(role_reasons)
