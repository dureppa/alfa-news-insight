# Документация

- [Качество рекомендаций и мониторинг](recommendations/quality-improvement.md) — аудит MVP, ограниченный пилот Gemma, продуктовые метрики и порядок оценки.

Актуальная навигация по реализации на 26 октября 2026 года. Начало работы и общий
запуск — в [корневом README](../README.md). Правила разработки — в [AGENTS.md](../AGENTS.md).
Описание текущего поведения сверяется с кодом; датированные эксперименты и планы
не означают, что соответствующая функция включена в вашей установке.

## Сайт и API

- [Контракт фронтенда](frontend/README.md) — маршруты, поля, две ленты, потоковый разбор, заметки и группы.
- [Графика приветственной страницы](frontend/welcome-assets.md) — локальный ассет, промпт генерации и слои движения.

- [Аватары профиля](frontend/avatars.md) — набор, сохранение выбора и промпты изображений.
- [Уточнения требований](frontend/requirements.md) — статус удаления закрытых материалов.
- [Бэкенд](backend/README.md) — HTTP API, хранение, режимы данных, подключения и ограничения.
- [Миграции](backend/migrations.md) — версии пяти схем, совместимость и переход существующей БД.
- [Управляемое развёртывание](backend/deployment.md) — проверенный выпуск, backup, готовность и возврат.
- [Автоматическое обновление сервера](development/automatic-delivery.md) — успешный CI main, публикация и включение серверного этапа.
- [Чаты разбора и группы](backend/chat.md) — поток, контекст, история, остановка и тесты.
- [Совместимое уточнение выделения](backend/agent.md) — отдельный запрос EXPLAIN и его ошибки.
- [Архитектура](architecture.md) — компоненты и потоки данных в текущем Compose.
- [Модель данных](data-model.md) — пять схем PostgreSQL, таблицы и границы модулей.
- [OpenAPI](openapi.md) — живая схема FastAPI и особенности потокового ответа.
- [Ручная проверка](verification.md) — актуальный путь `/` → `/business` → `/home` и дополнительные действия.
- [Автоматические и сквозные проверки](e2e.md) — что запускает `just project-check` и что он не проверяет.
- [Перенос на сервер](backend/server.md) — архив и восстановление PostgreSQL, volumes и запуск.
- [Защита публичной установки](backend/security.md) — reverse proxy, CDN/WAF, лимиты и аварийные действия.

## Сбор и подбор новостей

- [Рекомендации для защиты](recommendations/submission.md) — сравнение методов, продуктовые данные и сценарий демо.
- [Карта рекомендаций](recommendations/README.md) и [CLI](recommendations/guide.md).
- [Контрольный набор качества](recommendations/quality-suite.md) — 120 авторских пар, хронология/v3 и слепой экспорт.
- [Типы карточек](recommendations/impact.md) — риск, возможность и наблюдение для компании без LLM.
- [Гибридный поиск и новый источник](recommendations/hybrid-search.md) — офлайн-сравнение с v3 и Retail.ru.
- [Локальный cross-encoder, очередь и кеш](recommendations/local-ranking.md) — эксперимент под флагом, v3 по умолчанию.
- [Подготовка коротких карточек](recommendations/local-pipeline.md) — текущий `news-worker` без LLM.
- [Инкрементальный сбор](recommendations/incremental.md) — интервалы, HTTP-кеш и диагностика.
- [PDF и веб-статьи](recommendations/pdf-corpus.md) — адаптер готовых PDF, происхождение и архивный поиск.
- [Эмбеддинги](recommendations/embeddings.md) — локальный энкодер и методы сравнения.
- Отчёты конкретных прогонов: [проверка конвейера](recommendations/pipeline-validation.md),
  [оценка карточек](recommendations/card-review.md), [качество извлечения](recommendations/quality.md),
  [сравнение методов](recommendations/comparison.md), [ранняя проверка](recommendations/validation.md).

## Агент и PDF

- [Карта агента](agent/README.md) — шлюз, исполнение, сохранение, поиск, передача результатов.
- [Адаптер разбора](agent/insight-adapter.md) — `RunSnapshot` → `Insight` и источники.
- [Банковский RAG](agent/bank-rag.md), [корпус блоков](agent/layout-corpus.md),
  [улучшение пользовательского текста](agent/product-improvements.md).
- [Карта PDF](pdf/README.md) — одиночная и пакетная подготовка, Docker, БД и качество.
- [Координатный слой](pdf/layout.md) — слова, блоки, геометрия и выбранные области.

## История и развитие

- [Разработка репозитория](development/README.md) — подготовка окружения и процесс PR.
- [Настройки GitHub](development/github-settings.md) — обязательный CI и автономные слияния через PR.
- [Выпуск образов](development/releases.md) — закреплённые зависимости, CI и GHCR по SHA/digest.
- [План улучшений репозитория](development/repository-roadmap.md) — одобренные этапы, статусы и ограничения.
- [Итоги улучшений репозитория](development/completion-report.md) — PR, успешная публикация и граница серверного CD.
- [Архитектурные решения](decisions/README.md) — причины инфраструктурных решений.

- [Проект фонового обновления](backend/background-pipeline.md) — предложение от 23 октября;
  текущий worker реализует только часть этого проекта, очередь подробного анализа не реализована этим этапом; очередь рекомендаций описана отдельно.
- [Дневник интеграции](integration-diary.md) — датированные гипотезы о будущем банковском контуре.
- [История интеграционных проверок](backend/validation-history.md) — локальные UUID, версии, расходы и ограничения прежних прогонов.
- [Соглашение о коммитах](commits.md) — формат сообщений и правила проверки изменений.

Файлы сдачи: [README](../README.md), [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES),
[compose.yaml](../compose.yaml), `.python-version`, `.nvmrc`,
`backend/requirements.lock`, `frontend/package-lock.json`, `pdf_ingestion/uv.lock`.
Новые тематические документы добавляются в профильные папки и их карты.


[Показы карточек, продуктовые метрики и регулярный мониторинг](recommendations/monitoring.md): пакетный `/api/insights/events`, необязательные `requestId`/`sourceId`, ежедневный отчёт PostgreSQL. Сбор и проверка очереди каждые пять минут; новый ранкер остаётся выключенным после контрольного сравнения.

[Сравнение всех конфигураций](recommendations/configuration-comparison.md) и [ограниченный пилот BM25 + E5 + Gemma](recommendations/llm-selection.md): результаты раздельных наборов, проверка оснований, команды и возврат к v3.

[Публичная версия и собственные данные](development/publication.md).
