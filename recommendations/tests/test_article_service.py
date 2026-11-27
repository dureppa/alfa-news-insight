import asyncio
import math
from datetime import datetime, timedelta

import httpx2
import pytest

from agent.contracts import AudienceRole
from recommendations.article_filters import facet_matches
from recommendations.article_models import CardPresentation, PreparedArticle
from recommendations.article_recommendations import ArticleRecommendationService, article_queries
from recommendations.impact import ArticleFeatures, CompanyArticleAssessment
from recommendations.models import Article
from recommendations.news import NewsCollector
from recommendations.pagination import InvalidCursorError
from recommendations.pipeline import PipelineSettings, prepare_cycle
from recommendations.preview import PREPARATION_VERSION, preview_span
from recommendations.semantic import SemanticSearch, VectorRecord
from recommendations.tests.conftest import NOW, MemoryRepository, article, company


class TopicEncoder:
    __test__ = False
    model_id = "test-semantic-topics-v1"
    dimension = 6

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        self.calls.append(texts)
        result = []
        for text in texts:
            text = text.lower()
            values = [
                float(any(word in text for word in words))
                for words in (
                    ("кредит", "ставк", "лизинг"),
                    ("строител",),
                    ("депозит",),
                    ("валют", "курс"),
                    ("футбол",),
                )
            ]
            values.append(float(not any(values)))
            norm = math.sqrt(sum(value * value for value in values))
            result.append(tuple(value / norm for value in values))
        return tuple(result)


class ArticleMemoryRepository(MemoryRepository):
    def __init__(self) -> None:
        super().__init__()
        self.records: dict[str, VectorRecord] = {}
        self.cards: dict[str, CardPresentation] = {}
        self.failures: set[str] = set()
        self.features: dict[str, ArticleFeatures] = {}
        self.assessments: dict[str, CompanyArticleAssessment] = {}

    def pending_article_features(self, limit: int) -> tuple[Article, ...]:
        return tuple(a for key, a in self.articles.items() if key not in self.features)[:limit]

    def get_article_features(self, source_id: str) -> ArticleFeatures | None:
        return self.features.get(source_id)

    def save_article_features(self, features: ArticleFeatures) -> None:
        self.features[features.source_id] = features

    def get_assessment(self, key: str) -> CompanyArticleAssessment | None:
        return self.assessments.get(key)

    def save_assessment(self, assessment: CompanyArticleAssessment) -> None:
        self.assessments[assessment.key] = assessment

    def get_vectors(self, keys: tuple[str, ...]) -> tuple[VectorRecord, ...]:
        return tuple(self.records[key] for key in keys if key in self.records)

    def save_vectors(self, records: tuple[VectorRecord, ...]) -> None:
        self.records.update((record.key, record) for record in records)

    def insert_article(self, item: Article) -> bool:
        if item.source.source_id in self.articles:
            return False
        self.save_article(item)
        return True

    def pending_cards(self, version: str, model: str, limit: int) -> tuple[Article, ...]:
        return tuple(
            item
            for key, item in self.articles.items()
            if key not in self.failures
            and (
                key not in self.cards
                or self.cards[key].preparation_version != version
                or self.cards[key].embedding_model != model
            )
        )[:limit]

    def save_card(self, card: CardPresentation) -> None:
        self.cards[card.source_id] = card

    def save_card_failure(self, source_id: str, version: str, model: str, code: str) -> None:
        self.failures.add(source_id)

    def list_cards(self) -> tuple[PreparedArticle, ...]:
        return tuple(self.get_card(key) for key in self.cards)

    def get_card(self, source_id: str) -> PreparedArticle:
        return PreparedArticle(article=self.articles[source_id], card=self.cards[source_id])


def article_setup(
    count: int = 25,
    *,
    as_of: datetime = NOW,
) -> tuple[ArticleMemoryRepository, TopicEncoder, ArticleRecommendationService]:
    repo = ArticleMemoryRepository()
    repo.companies["U_UNIT"] = company()
    encoder = TopicEncoder()
    for i in range(count):
        item = article(
            f"Кредитные ставки для бизнеса {i}. Подробный текст источника для проверки превью.",
            url=f"https://www.cbr.ru/press/article-{i}",
            published=as_of - timedelta(minutes=i),
        )
        item = item.model_copy(
            update={
                "source": item.source.model_copy(
                    update={"title": f"Кредитные ставки {i}", "fetched_at": as_of}
                )
            }
        )
        repo.save_article(item)
    search = SemanticSearch(encoder, repo)
    asyncio.run(prepare_cycle(repo, search, PipelineSettings()))
    return repo, encoder, ArticleRecommendationService(repo, search)


def test_raw_articles_get_preview_index_and_pages_without_event_extraction() -> None:
    repo, encoder, service = article_setup()
    assert not repo.events and not repo.extractions
    result = service.recommend_articles("U_UNIT", "finance", as_of=NOW)
    assert len(result.articles) == 10 and result.next_cursor
    assert all(item.status == "semantic_candidate" for item in result.articles)
    first = result.next_cursor
    result2 = service.recommend_articles("U_UNIT", "finance", cursor=first)
    assert [row.rank for row in result2.articles] == list(range(11, 21))
    assert result2.next_cursor
    last = service.recommend_articles("U_UNIT", "finance", cursor=result2.next_cursor)
    assert len(last.articles) == 5 and last.next_cursor is None
    calls = len(encoder.calls)
    assert service.recommend_articles("U_UNIT", "finance", cursor=first) == result2
    assert len(encoder.calls) == calls
    with pytest.raises(InvalidCursorError):
        service.recommend_articles("U_UNIT", "risk", cursor=first)
    with pytest.raises(InvalidCursorError):
        service.recommend_articles("U_OTHER", "finance", cursor=first)


def test_source_context_preserves_exact_quotes_and_scope() -> None:
    repo, _, service = article_setup(1)
    source_id = service.recommend_articles("U_UNIT", "finance", as_of=NOW).articles[0].source_id
    context = service.build_agent_context("U_UNIT", source_id, "finance", as_of=NOW)
    assert context.event.event_id == source_id
    assert context.audience_role == "finance" and context.bank_materials == ()
    assert all(fact.text in repo.get_source(fact.source_id).text for fact in context.event.facts)
    assert "не подтверждает персональный эффект" in context.relevance_reasons[0]
    assert context.event.occurred_at is None


def test_article_context_publication_date_uses_moscow_day_consistently() -> None:
    repo, _, service = article_setup(1)
    source_id = next(iter(repo.cards))
    item = repo.articles[source_id]
    repo.articles[source_id] = item.model_copy(
        update={
            "source": item.source.model_copy(
                update={"published_at": NOW + timedelta(hours=22, minutes=30)}
            )
        }
    )
    context = service.build_agent_context(
        "U_UNIT", source_id, "finance", as_of=NOW + timedelta(days=1)
    )
    assert context.event.published_at == (NOW + timedelta(days=1)).date()
    assert all(f.published_at == context.event.published_at for f in context.event.facts)


def test_unrelated_undated_old_future_and_missing_profile_facts_are_not_filler() -> None:
    repo, _, service = article_setup(0)
    for text, when in (
        ("Футбол и болельщики.", NOW),
        ("Кредитные ставки.", None),
        ("Ставки.", NOW - timedelta(days=31)),
        ("Ставки.", NOW + timedelta(days=1)),
    ):
        repo.save_article(article(text, published=when))
    asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    assert not service.recommend_articles("U_UNIT", "finance", as_of=NOW).articles
    record = repo.companies["U_UNIT"]
    repo.companies["U_EMPTY"] = record.model_copy(
        update={
            "company_id": "U_EMPTY",
            "profile": record.profile.model_copy(update={"facts": ()}),
            "flags": {},
            "sector": None,
        }
    )
    assert not service.recommend_articles("U_EMPTY", "risk", as_of=NOW).articles


def test_repeat_preparation_reuses_vectors_and_backlog_without_news_fetch() -> None:
    repo, encoder, service = article_setup(2)
    calls = len(encoder.calls)
    report = asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    assert report.prepared == 0 and report.llm_calls == 0
    assert len(encoder.calls) == calls
    repo.save_article(article("Кредитные ставки для предприятий в следующем периоде."))
    report = asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    assert report.prepared == 1 and len(repo.cards) == 3


def test_previews_preserve_forecast_negation_and_exact_offsets() -> None:
    item = article(
        "Заголовок\nЗаголовок\nМосква. 24 октября. INTERFAX.RU - Ставка может не измениться. "
        + "Подробности источника. " * 30
    )
    source = item.source.model_copy(update={"title": "Заголовок"})
    preview, start, end = preview_span(source)
    assert preview.startswith("Ставка может не измениться.")
    assert "INTERFAX" not in preview and "Заголовок" not in preview
    assert len(preview) <= 361
    assert " ".join(source.text[start:end].split()) == preview.rstrip("…")
    assert PREPARATION_VERSION


def test_topic_anchor_does_not_confuse_currency_or_bank_list_with_financing() -> None:
    record = company(FTS_FLAG="0.0", FTS_COUNTRY_NAME="")
    query = next(q for q in article_queries(record) if q.label == "финансирование")
    assert not facet_matches(record, query, "Рубль укрепился к доллару, курс изменился.")
    assert not facet_matches(record, query, "Опубликован список кредитных организаций.")
    assert facet_matches(record, query, "Банк России сохранил ключевую ставку.")
    processor = company(MAINOKVED_CODE="10.20", MAINOKVED_NAME="Переработка и консервирование рыбы")
    activity = next(q for q in article_queries(processor) if q.label == "деятельность компании")
    assert facet_matches(processor, activity, "Изменено финансирование рыбной отрасли.")
    assert not facet_matches(processor, activity, "Изменены курсы валют.")


def test_source_outage_still_prepares_saved_backlog_without_model_calls() -> None:
    repo, _, service = article_setup(0)
    repo.save_article(article("Кредитные ставки для предприятий."))

    async def scenario() -> None:
        async with httpx2.AsyncClient(
            transport=httpx2.MockTransport(lambda _: httpx2.Response(503))
        ) as client:
            report = await prepare_cycle(
                repo, service.semantic, PipelineSettings(), NewsCollector(client)
            )
        assert report.state == "partial" and report.prepared == 1 and report.llm_calls == 0
        assert set(report.errors) == {
            "cbr: feed_unavailable",
            "interfax: feed_unavailable",
            "retail: feed_unavailable",
        }
        assert len(repo.cards) == 1

    asyncio.run(scenario())


def test_roles_only_reorder_the_same_applicable_candidates_and_unknown_role_fails() -> None:
    _, _, service = article_setup(12)
    roles: tuple[AudienceRole, ...] = ("finance", "management", "risk")
    sets = [
        {
            r.source_id
            for r in service.recommend_articles("U_UNIT", role, as_of=NOW, limit=100).articles
        }
        for role in roles
    ]
    assert sets[0] == sets[1] == sets[2]
    with pytest.raises(ValueError):
        service.recommend_articles("U_UNIT", "unknown", as_of=NOW)  # type: ignore[arg-type]


def test_article_cursor_rejects_an_updated_company_snapshot() -> None:
    repo, _, service = article_setup(12)
    first = service.recommend_articles("U_UNIT", "finance", as_of=NOW)
    assert first.next_cursor
    record = repo.companies["U_UNIT"]
    repo.companies["U_UNIT"] = record.model_copy(
        update={"source": record.source.model_copy(update={"source_id": "new-company-snapshot"})}
    )
    with pytest.raises(InvalidCursorError):
        service.recommend_articles("U_UNIT", "finance", cursor=first.next_cursor)


def test_agent_context_includes_supported_mechanism_and_its_exact_source_quote() -> None:
    repo, _, service = article_setup(0)
    item = article("Банк России повысил ключевую ставку до 15%. Подробности решения.")
    item = item.model_copy(
        update={
            "source": item.source.model_copy(
                update={"title": "Банк России повысил ключевую ставку до 15%."}
            )
        }
    )
    repo.save_article(item)
    asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    context = service.build_agent_context("U_UNIT", item.source.source_id, "finance", as_of=NOW)
    assert any("При новом заимствовании" in reason for reason in context.relevance_reasons)
    assert any("Банк России повысил" in fact.text for fact in context.event.facts)
    assert all(f.text in item.source.text for f in context.event.facts)
    assert context.event.occurred_at is None


def test_restaurant_feed_prioritizes_known_payroll_channel_without_grocery_filler() -> None:
    repo, _, service = article_setup(0)
    repo.companies["U_UNIT"] = company(
        MAINOKVED_CODE="56.10",
        MAINOKVED_NAME="Деятельность ресторанов и услуги по доставке продуктов питания",
        CL_PRODUCT_LOA_MARK="0.0",
        CL_PRODUCT_ZPP_MARK="1.0",
        FTS_FLAG="0.0",
        FTS_COUNTRY_NAME="",
    )
    for key, title in (
        ("grocery", "Сеть магазинов: выросли продажи продуктов питания"),
        ("wages", "В России повысили МРОТ для работодателей"),
    ):
        item = article(title, url="https://www.cbr.ru/press/" + key)
        item = item.model_copy(update={"source": item.source.model_copy(update={"title": title})})
        repo.save_article(item)
    asyncio.run(prepare_cycle(repo, service.semantic, PipelineSettings()))
    from recommendations.impact import assess_company_article

    roles: tuple[AudienceRole, ...] = ("management", "finance", "risk")
    for role in roles:
        result = service.recommend_articles("U_UNIT", role, as_of=NOW)
        assert len(result.articles) == 1
        source = repo.get_card(result.articles[0].source_id).article.source
        assert "МРОТ" in source.title
        assert assess_company_article(repo.get_company("U_UNIT").profile, source).kind == "risk"
