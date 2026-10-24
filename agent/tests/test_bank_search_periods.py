import pytest

from agent.bank_rag.periods import matches_period
from agent.bank_rag.semantic_experiment import SemanticIndex
from agent.contracts import SourceFragment


@pytest.mark.parametrize(
    ("query", "text", "expected"),
    [
        ("Прогноз ставки на конец 2030 года", "Прогноз на конец 2027 года: 12%.", False),
        ("Прогноз ставки на конец 2027 года", "В 2026 г. ожидаем 12% на конец 2027 г.", True),
        ("Прогноз 2026 и 2027", "Ожидаем 12% в 2027 г.", False),
        ("Прогноз 2026 и 2027", "2026: 14%, 2027: 12%.", True),
        ("Потребление 4К26", "Рост потребления в 4К26 на нулевой отметке.", True),
        ("Потребление 4К26", "Рост потребления в 3К26 на нулевой отметке.", False),
        ("Потребление 4К2026", "Рост потребления в 4К26 на нулевой отметке.", True),
        ("Потребление в 2026", "Рост потребления в 4К26 на нулевой отметке.", True),
        ("Итоги 1П26", "Показатели 2П26 выросли.", False),
        ("Итоги 1П26", "Показатели 1П2026 выросли.", True),
        ("Ставка 14,0%", "Прогноз по ставке неопределён.", True),
        ("Прогноз на следующий год", "Период явно не указан.", True),
        ("Прогноз 2030", "Число 12030 не является годом.", False),
    ],
)
def test_explicit_period_gate(query: str, text: str, expected: bool) -> None:
    assert matches_period(query, text) is expected


class FakeEncoder:
    def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
        return tuple((0.0, 1.0) if "другой" in text else (1.0, 0.0) for text in texts)


def test_semantic_vectors_stay_bound_to_ids_and_apply_period_before_top_k() -> None:
    fragments = (
        SourceFragment(id="id-900", source_id="pdf", kind="bank_context", text="Ставка 2027"),
        SourceFragment(id="id-2", source_id="pdf", kind="bank_context", text="Ставка 2030"),
        SourceFragment(id="id-17", source_id="pdf", kind="bank_context", text="другой абзац 2030"),
    )
    index = SemanticIndex(fragments, FakeEncoder())
    found = index.search("Ставка 2030", limit=1)
    assert found[0][0].id == "id-2"
    assert found[0][0].text == "Ставка 2030"
    assert index.search("Ставка 2040") == ()
    assert index.search("Ставки депозитов") == ()


@pytest.mark.parametrize(
    "vectors", [(), ((1.0, 0.0), (1.0, 0.0)), ((0.0, 0.0),), ((float("nan"),),)]
)
def test_semantic_index_rejects_unaligned_or_invalid_vectors(
    vectors: tuple[tuple[float, ...], ...],
) -> None:
    class BrokenEncoder:
        def encode(self, texts: tuple[str, ...]) -> tuple[tuple[float, ...], ...]:
            return vectors

    fragment = SourceFragment(id="one", source_id="pdf", kind="bank_context", text="Текст")
    with pytest.raises(ValueError):
        SemanticIndex((fragment,), BrokenEncoder())
