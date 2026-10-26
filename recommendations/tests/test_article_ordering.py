from datetime import timedelta

import pytest

from recommendations.article_models import CardPresentation, PreparedArticle, RankedArticle
from recommendations.article_ordering import order_articles, policy_decision_key
from recommendations.models import SemanticEvidence
from recommendations.preview import PREPARATION_VERSION
from recommendations.tests.conftest import NOW, article


def prepared(title: str, url: str, days: int = 0) -> PreparedArticle:
    item = article(title, url=url, published=NOW + timedelta(days=days))
    item = item.model_copy(update={"source": item.source.model_copy(update={"title": title})})
    return PreparedArticle(
        article=item,
        card=CardPresentation(
            source_id=item.source.source_id,
            content_sha256=item.content_sha256,
            preparation_version=PREPARATION_VERSION,
            embedding_model="test",
            prepared_at=NOW,
            preview=title,
            excerpt_start=0,
            excerpt_end=len(title),
        ),
    )


def ranked(item: PreparedArticle, strength: int = 1) -> RankedArticle:
    return RankedArticle(
        source_id=item.article.source.source_id,
        rank=0,
        semantic=SemanticEvidence(
            model_id="test",
            text_version="test",
            score=0.9,
            query_sha256="query",
            passage_sha256="passage",
            matched_text=item.article.source.text,
        ),
        company_reason="Test",
        company_fact_ids=("known",),
        role_priority=1,
        connection_strength=strength,
    )


def test_same_policy_decision_prefers_primary_source_but_keeps_forecasts_and_other_dates() -> None:
    items = (
        prepared(
            "Банк России сохранил ключевую ставку на уровне 14%",
            "https://www.interfax.ru/business/1",
        ),
        prepared(
            "Банк России принял решение сохранить ключевую ставку на уровне 14,00% годовых",
            "https://www.cbr.ru/press/2",
        ),
        prepared(
            "Аналитики ожидают, что ЦБ сохранит ключевую ставку на уровне 14%",
            "https://www.interfax.ru/business/3",
        ),
        prepared(
            "Банк России сохранил ключевую ставку на уровне 14%",
            "https://www.interfax.ru/business/4",
            1,
        ),
        prepared(
            "Банк России повысил прогноз по средней ставке на 2027 год",
            "https://www.interfax.ru/business/5",
        ),
    )
    assert policy_decision_key(items[0]) == policy_decision_key(items[1])
    assert policy_decision_key(items[2]) is None and policy_decision_key(items[4]) is None
    result = order_articles(
        tuple(ranked(x) for x in items), {x.article.source.source_id: x for x in items}
    )
    assert {x.source_id for x in result} == {x.article.source.source_id for x in items[1:]}


@pytest.mark.parametrize("channel", ["rates", "fx"])
def test_first_five_use_other_applicable_topics_without_dropping_macro_from_the_feed(
    channel: str,
) -> None:
    title = "Прогноз ключевой ставки" if channel == "rates" else "Курс рубля"
    items = tuple(
        prepared(f"{title}: сценарий {i}", f"https://www.interfax.ru/business/{i}")
        for i in range(4)
    ) + tuple(
        prepared(f"Условия бизнеса {i}", f"https://www.interfax.ru/business/other{i}")
        for i in range(3)
    )
    rows = tuple(
        ranked(x, 2 if channel == "fx" else 1).model_copy(
            update={"matched_facets": ("валютные условия",) if channel == "fx" and i < 4 else ()}
        )
        for i, x in enumerate(items)
    )
    result = order_articles(rows, {x.article.source.source_id: x for x in items})
    macro = {x.source_id for x in rows[:4]}
    assert sum(x.source_id in macro for x in result[:5]) == 2
    assert {x.source_id for x in result} == {x.source_id for x in rows}
    assert order_articles(rows[:4], {x.article.source.source_id: x for x in items}) == rows[:4]


def test_hybrid_first_page_combines_rate_and_fx_into_one_macro_slot() -> None:
    items = (
        prepared("Прогноз ключевой ставки", "https://www.cbr.ru/press/rate"),
        prepared("Курс рубля", "https://www.interfax.ru/business/fx"),
        *(
            prepared(f"Отраслевое изменение {i}", f"https://www.interfax.ru/business/sector{i}")
            for i in range(4)
        ),
    )
    rows = (
        ranked(items[0]),
        ranked(items[1], 2).model_copy(update={"matched_facets": ("валютные условия",)}),
        *(ranked(item, 3) for item in items[2:]),
    )
    result = order_articles(rows, {i.article.source.source_id: i for i in items}, macro_limit=1)
    assert result[:5] == (rows[0], *rows[2:])
    assert result[-1] == rows[1]
