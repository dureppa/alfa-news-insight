import pytest

from recommendations.impact import assess_company_article, extract_features
from recommendations.models import Article
from recommendations.tests.conftest import article, company
from recommendations.tests.test_article_service import ArticleMemoryRepository


def news(title: str, body: str = "") -> Article:
    item = article(title + "\n" + body)
    return item.model_copy(update={"source": item.source.model_copy(update={"title": title})})


@pytest.mark.parametrize(
    "loan,deposit,kind",
    [
        ("1.0", "0.0", "risk"),
        ("0.0", "1.0", "opportunity"),
        ("1.0", "1.0", "watch"),
        ("0.0", "0.0", "watch"),
    ],
)
def test_rate_direction_is_personal_and_mixed_effects_are_retained(
    loan: str, deposit: str, kind: str
) -> None:
    profile = company(CL_PRODUCT_LOA_MARK=loan, CL_PRODUCT_DEP_MARK=deposit).profile
    source = news("Банк России повысил ключевую ставку до 15%").source
    result = assess_company_article(profile, source)
    assert result.kind == kind
    assert len(result.effects) == (loan == "1.0") + (deposit == "1.0")
    for effect in result.effects:
        assert source.text[effect.evidence.start : effect.evidence.end] == effect.evidence.quote
        assert set(effect.company_fact_ids) <= {f.id for f in profile.facts}
        assert effect.conditions
    if loan == deposit == "1.0":
        assert {e.kind for e in result.effects} == {"risk", "opportunity"}
        assert "разнонаправлены" in result.reason


@pytest.mark.parametrize(
    "title",
    [
        "Банк России повысил прогноз по средней ставке",
        "Банк России сохранил ключевую ставку",
        "Банк России не повысил ключевую ставку",
        "Аналитики ожидают повышения ключевой ставки",
    ],
)
def test_forecasts_unchanged_decisions_and_negations_do_not_borrow_old_direction(
    title: str,
) -> None:
    source = news(title, "В прошлом году Банк России повысил ключевую ставку.").source
    assert assess_company_article(company().profile, source).kind == "watch"


def test_decrease_has_inverse_effect_and_household_deposits_are_not_corporate() -> None:
    profile = company(CL_PRODUCT_LOA_MARK="0.0", CL_PRODUCT_DEP_MARK="1.0").profile
    assert (
        assess_company_article(profile, news("Банк России снизил ключевую ставку").source).kind
        == "risk"
    )
    assert (
        assess_company_article(
            company().profile, news("Банк России снизил ключевую ставку").source
        ).kind
        == "opportunity"
    )
    assert (
        assess_company_article(
            profile, news("Банк повысил ставки по вкладам населения").source
        ).kind
        == "watch"
    )
    assert (
        assess_company_article(
            profile, news("Нацбанк Казахстана повысил ключевую ставку").source
        ).kind
        == "watch"
    )


def test_proposed_payroll_cost_requires_positive_known_product_and_preserves_condition() -> None:
    source = news(
        "Комитет Госдумы одобрил законопроект об изменении МРОТ",
        "МРОТ повышается на 6,8%. Это только первое чтение.",
    ).source
    profile = company(CL_PRODUCT_ZPP_MARK="1.0").profile
    result = assess_company_article(profile, source)
    assert result.kind == "risk" and result.stage == "proposed"
    assert "Если предложение будет принято" in result.reason
    assert assess_company_article(company().profile, source).kind == "watch"
    unknown = profile.model_copy(
        update={"missing_fields": (*profile.missing_fields, "CL_PRODUCT_ZPP_MARK")}
    )
    assert assess_company_article(unknown, source).kind == "watch"


def test_deposit_protection_is_conditional_and_sector_eligibility_is_not_invented() -> None:
    source = news(
        "Включение в ССВ банков для юрлиц одобрено в первом чтении",
        "Защита средств юридических лиц будет зависеть от категории вкладчика.",
    ).source
    profile = company(CL_PRODUCT_DEP_MARK="1.0").profile
    assessment = assess_company_article(profile, source)
    assert assessment.kind == "opportunity" and "категория" in assessment.reason.lower()
    support = news("Правительство РФ утвердило субсидии для строительных компаний").source
    assert assess_company_article(profile, support).kind == "opportunity"
    other = company(MAINOKVED_CODE="47.25", MAINOKVED_NAME="Торговля напитками").profile
    assert assess_company_article(other, support).kind == "watch"
    alcohol = news("Введены новые требования для розничных магазинов алкоголя").source
    assert assess_company_article(other, alcohol).kind == "watch"


def test_role_free_cache_is_invalidated_by_profile_and_rejects_changed_quotes() -> None:
    repo = ArticleMemoryRepository()
    profile = company().profile
    source = news("Банк России повысил ключевую ставку").source
    first = assess_company_article(profile, source, repo)
    assert assess_company_article(profile, source, repo) == first
    assert len(repo.assessments) == len(repo.features) == 1
    changed = company(CL_PRODUCT_LOA_MARK="0.0", CL_PRODUCT_DEP_MARK="1.0").profile
    second = assess_company_article(changed, source, repo)
    assert second.key != first.key and second.kind == "opportunity"
    assert len(repo.assessments) == 2 and len(repo.features) == 1
    repo.assessments.clear()
    features = extract_features(source)
    bad = features.signals[0].model_copy(
        update={"evidence": features.signals[0].evidence.model_copy(update={"quote": "invented"})}
    )
    repo.features[source.source_id] = features.model_copy(update={"signals": (bad,)})
    with pytest.raises(ValueError, match="quote mismatch"):
        assess_company_article(profile, source, repo)


def test_registration_city_does_not_establish_regional_payroll_exposure() -> None:
    profile = company(CL_PRODUCT_ZPP_MARK="1.0", CITY="г. Москва").profile
    source = news(
        "В Москве повысили МРОТ", "Региональный МРОТ повысили на 10%. Законодательство РФ."
    ).source
    assert assess_company_article(profile, source).kind == "watch"


def test_article_mentions_keep_exact_spans_without_inventing_jurisdiction() -> None:
    from recommendations.impact import extract_features
    from recommendations.tests.conftest import article

    item = article("Росстат сообщил о ценах в России. Банк России сохранил ставку.")
    features = extract_features(item.source)
    assert features.organization_mentions and features.territory_mentions
    for span in (*features.organization_mentions, *features.territory_mentions):
        assert item.source.text[span.start : span.end] == span.quote
    unknown = extract_features(article("Неизвестный участник обсуждает рынок.").source)
    assert not unknown.organization_mentions and not unknown.territory_mentions


def test_currency_and_trade_observations_do_not_infer_personal_direction() -> None:
    profile = company().profile
    for title, topic in (
        ("Рубль вырос на Московской бирже", "fx"),
        ("Россия ввела новые импортные пошлины", "trade"),
    ):
        item = news(title)
        features = extract_features(item.source)
        assert any(s.topic == topic for s in features.signals)
        assert assess_company_article(profile, item.source).kind == "watch"


def test_future_tense_without_an_announcement_cannot_establish_personal_impact() -> None:
    profile = company(CL_PRODUCT_ZPP_MARK="1.0").profile
    for title in (
        "Банк России снизит ключевую ставку",
        "В России вырастет МРОТ",
        "Эксперты: Банк России повысит ключевую ставку",
    ):
        source = news(title).source
        assessment = assess_company_article(profile, source)
        assert (
            assessment.stage == "forecast" and assessment.kind == "watch" and not assessment.effects
        )
    announced = assess_company_article(
        profile, news("Банк России объявил: повысит ключевую ставку").source
    )
    assert announced.stage == "announced" and announced.kind == "risk"
    assert announced.effects[0].conditions[0].startswith("При вступлении меры в силу")
