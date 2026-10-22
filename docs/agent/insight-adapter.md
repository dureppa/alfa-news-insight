# Передача завершённого запуска в интерфейс

`backend/agent_adapter.py` — чистый адаптер без LLM, сети и записи в БД.
Он принимает `RunSnapshot` из `PostgresRunRepository.get(...)` либо
`SavedRun.as_snapshot()`, проверяет компанию, направление и актуальный grounding,
после чего возвращает `InsightExport`. Контракты HTTP и ML не менялись.

## Вызов из backend

```python
from backend.agent_adapter import SourceMetadata, completed_run_to_insight

bundle = completed_run_to_insight(
    snapshot,
    company_id=authorized_company_id,
    audience_role=authorized_direction,
    news_source_id=news_source_id,
    sources=source_catalogue,
)
```

`source_catalogue` — словарь `source_id: SourceMetadata`. Для каждого цитируемого
источника нужны реальные title и kind (`news`, `company_csv`, `bank_document`),
при наличии published_at и HTTPS URL. SourceMetadata — Pydantic-модель.

Метаданные новости и CSV можно прочитать существующим
`RecommendationService.repository.get_source(source_id)`; синхронное чтение из
async HTTP-обработчика нужно вынести через `asyncio.to_thread`. Метаданные PDF
поставляет слой PDF-хранилища. Адаптер не угадывает название документа из его ID
и не обращается к исходным файлам. Явный `news_source_id` должен принадлежать
событию этого запуска. Метаданные нужны только цитируемым источникам.

До вызова backend авторизует компанию пользователя, проверяет направление и
выбирает подходящий сохранённый запуск. Нельзя брать просто последний запуск
всей системы. Адаптер дополнительно проверяет точное совпадение company_id и
роли (включая None). Он не заменяет авторизацию, каталог карточек или кеш.

## Как использовать результат

- `GET /api/insights`: из bundle.insight взять только id и fields в InsightCard.
  Существующие пагинация и фильтр directionId остаются в backend.
- `GET /api/insights/{id}`: вернуть bundle.insight. id — UUID запуска, а не общий
  ID новости: результат связан с одной компанией, ролью и версией анализа.
- В Section.evidence.url находится `/sources/{document_id}` — маршрут страницы
  frontend. Она обращается к существующему `GET /api/sources/{id}`.
- `GET /api/sources/{id}`: вернуть соответствующий SourceDocument из bundle.sources,
  предварительно проверив доступ к родительскому запуску. Нельзя открывать фрагмент
  другой компании по одному знанию его ID. SourceDocument содержит только исходный
  цитируемый фрагмент, а не весь CSV/документ.
- `bundle.bindings` сохраняет соответствие UI document_id, evidence_id, source_id
  и исходного URL. Это служебные данные, не дополнительные поля Insight.

InsightExport — внутренний комплект, его целиком не возвращают вместо Insight.
Для JSON существующих API использовать `model_dump(mode="json", by_alias=True)`.
Текущий Section поддерживает одну основную ссылку. Адаптер выбирает первую
цитату соответствующего типа, но сохраняет все цитируемые фрагменты в sources
и bindings. Интерфейс со множественными ссылками этим изменением не добавлен.

## Правила представления

| Поле | Источник |
|---|---|
| title | Реальный заголовок сохранённой новости |
| sourceName | Хост исходного URL; при отсутствии URL — название источника |
| summary | Проверенный механизм гипотезы целиком, без обрезания условий |
| impactKind | watch: техническая нейтральная политика, не финансовая классификация |
| happenedAt | Только occurred_at; для прогноза с неизвестной датой поле отсутствует |
| whatHappened | Утверждения event_fact |
| whyCompany | Проверенная интерпретация; основная ссылка на company_fact |
| impact | Механизм гипотезы |
| bankPosition | Только bank_position; при отсутствии body/evidence = null |
| checkNext | Список неизвестных параметров гипотезы с префиксом «Уточнить» |
| limitations | Условия, неизвестные параметры и предупреждения grounding/OCR |

Дата публикации показывается в Evidence/SourceDocument, не выдаётся за дату
события. Сырой текст интерпретации сохраняется; коды полей и длинные оговорки
не переписываются дополнительной генерацией. followups пуст: готовые вопросы
не выдумываются. Уточнение выделенного текста и публикация карточки здесь
не реализованы.

Только finalized может стать Insight. failed, insufficient_data и not_relevant
адаптер отклоняет. Backend оставляет их статус в служебном журнале; частичный
черновик в ленту не попадает. Ошибки метаданных — ошибка интеграции, их нельзя
маскировать выдуманным источником. Сырые тексты исключений клиенту не отдавать.

## Настоящий пример для fullstack

В `examples/` сохранён экспорт запуска
`16a5ea37-f4cc-48c1-9e21-c8aa02fe2982`, U_264, finance, промпт 6:

- [u264-insight.json](examples/u264-insight.json) — тело ответа подробного разбора.
- [u264-sources.json](examples/u264-sources.json) — четыре фрагмента для sources API.
- [u264-manifest.json](examples/u264-manifest.json) — привязки, область доступа и
  фактические метаданные источников для воспроизведения адаптера.

Это данные одного псевдонимизированного профиля; пример не относится к другим
компаниям. Не подставлять его как общий ответ всем пользователям и не хранить
в frontend/src. Новость анализировалась по проверенному заголовку/лиду, не по
полной статье; в запуске нет банковских материалов. Экспорт сохраняет полученный
анализ, не выполняет новую оценку его полезности или экономической корректности.

При наличии исходного SavedRun воспроизвести экспорт можно без API-ключа:

```python
import json
from pathlib import Path
from agent.local_run import SavedRun
from backend.agent_adapter import SourceMetadata, completed_run_to_insight

manifest = json.loads(Path("docs/agent/examples/u264-manifest.json").read_text())
saved = SavedRun.model_validate_json(Path("PATH_TO_SAVED_RUN.json").read_text())
bundle = completed_run_to_insight(
    saved.as_snapshot(),
    company_id=manifest["company_id"],
    audience_role=manifest["audience_role"],
    news_source_id=manifest["news_source_id"],
    sources={item["source_id"]: SourceMetadata.model_validate(item)
             for item in manifest["catalogue"]},
)
print(bundle.insight.model_dump_json(by_alias=True, indent=2))
```

Исходный запуск также можно получить из PostgreSQL по UUID и company_id.
Полный запуск, профиль, диагностика и ключи в примеры не включены.

## Проверка

`agent/tests/test_insight_adapter.py` входит в существующий `just test-agent` и
`just project-check`. Проверяются схема Insight, источники, даты, область доступа,
отказ для failed, повторный grounding и детерминированность. Дополнительно
адаптер выполнен на сохранённом U_264 с настоящим каталогом источников:
получены 6 секций и 4 фрагмента. Новых LLM-вызовов не было.


### Проверка FETCH → сохранённый запуск → Insight

`agent/tests/test_fetch_insight.py` выполняет управляемый цикл без HTTP и LLM:
сначала поиск и чтение фрагмента, затем настоящая сборка черновика через
`assemble_draft`, scripted VERIFY, сохранение/восстановление SavedRun JSON,
создание RunSnapshot и преобразование через `completed_run_to_insight`.
Проверяются первоначальный FETCH (finance) и уточнение поиска после VERIFY (risk),
для обоих типов bank_context и bank_position. Scripted ответы — технические
тестовые данные; это не оценка качества поиска или экономического вывода.

При каждом приёме фрагмента `_merge_fragment` берёт все поля текущего контекста,
заменяет только bank_materials и повторно валидирует AgentContext. Ранее ручная
пересборка перечисляла поля без audience_role, из-за чего роль становилась None.
Проверяются роль в ANALYZE и VERIFY, неизменность входного контекста, компания,
событие, причины отбора, лимит одной коррекции и счётчики вызовов инструментов.

В экспортированном источнике сохраняются исходный текст с переносами, страница,
дата и связь с source_id. Предупреждение OCR остаётся в grounding и limitations;
bank_context не становится официальной позицией банка. Для bank_position ссылка
блока ведёт на соответствующий SourceDocument. Запуск восстанавливается из JSON
без изменения роли и хеша снимка. Новых полей API и миграций здесь нет.

Это проверка файлового сохранения и контракта RunSnapshot для PostgreSQL;
драйвер и реальная БД в ней не вызываются. SQL-проверки остаются отдельными
тестами с AGENT_TEST_DATABASE_URL. Реальный BankTools ML-инженера, HTTP-выдача
источников и живой LLM в этом тесте не подключены.
