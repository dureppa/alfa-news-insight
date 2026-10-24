# Документация

- [Инкрементальный сбор и диагностика](recommendations/incremental.md) — пятиминутный интервал, HTTP-кеш и ошибки.
- [Предварительная оценка карточек](recommendations/card-review.md) — авторская разметка 58 пар.
- [Перенос на сервер](backend/server.md) — архив PostgreSQL и восстановление в новую/пустую БД.

- [Проверка конвейера карточек](recommendations/pipeline-validation.md) — реальные количества, задержки и ограничения качества.

- [Улучшение пользовательского разбора](agent/product-improvements.md) — целостность факта и порядок дальнейших шагов.

- [RAG по блокам PDF](agent/layout-corpus.md) — подключение сверенных областей к агенту и странице источника.

- [Координатный слой PDF](pdf/layout.md) — неизменяемые слова/блоки и геометрия поверх сырого результата, с отдельным режимом RAG.

- [Общий корпус PDF и веб-статей](recommendations/pdf-corpus.md) — адаптер готового PDF-парсера к подбору новостей, происхождение цитат и архив.

- [Автоматическая подготовка карточек](recommendations/local-pipeline.md) — сбор каждые пять минут, превью и локальная персонализация без LLM.
- [Фоновое обновление MVP](backend/background-pipeline.md) — исходный проект; сбор и короткие карточки реализованы отдельным worker.

- [Сравнение рекомендаций](recommendations/comparison.md) — проверка на новых статьях, результаты пяти методов и найденные ошибки.
- [Локальные эмбеддинги](recommendations/embeddings.md) — смысловые кандидаты до LLM, гибридное ранжирование и оценка.
- [Рекомендации](recommendations/README.md) — импорт CSV, новости, правила, CLI, контекст агента и проверки качества.
- [Фронтенд](frontend/README.md) — как устроены страницы и какой JSON они ждут от карточек и от агента.
- [Бэкенд](backend/README.md) — API экранов, PostgreSQL, каталог компаний и место подключения агента. Контракт полей по-прежнему на стороне фронтенда.
- [Банковский RAG](agent/bank-rag.md) — PostgreSQL-поиск по сохранённым PDF и ограничения первого baseline.
- [Агент](agent/README.md) — план, локальный прогон, критерии VERIFY, LLM API и передача результатов ML-команды. Код модуля: [agent/](../agent/README.md). [Передача карточки](agent/insight-adapter.md), [ТЗ RAG](agent/rag-spec.md).
- [PDF](pdf/README.md) — подготовка документов, Docker, пакетная обработка, PostgreSQL и качество текста.
- [Проверка сценария](verification.md) — демо-карточки и путь через страницу знакомства.
- [Схема](architecture.md), [OpenAPI](openapi.md), [браузерный прогон](e2e.md) — заготовки, содержимого ещё нет. [Модель данных](data-model.md) описывает таблицы `app` и границу со схемой `recommendations`.

Файлы сдачи в корне репозитория, не карта полей: [README.md](../README.md), [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES), `compose.yaml` (страницы, API и PostgreSQL), `backend/requirements.lock`, `frontend/package-lock.json`. Хеш замороженной версии туда не подставлен.

Перед push и pull request из корня репозитория запускается `just project-check`: линтеры и типы Python и TypeScript, тесты API, агента, страниц и PDF-модуля, а также сборка фронтенда. Агент разработки читает это из `AGENTS.md` в корне.
