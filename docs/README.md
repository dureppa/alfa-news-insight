# Документация

- [Фронтенд](frontend/README.md) — как устроены страницы и какой JSON они ждут от карточек и от агента.
- [Бэкенд](backend/README.md) — пока почти пусто: API ещё заглушка, контракт полей описан на стороне фронтенда.
- [Агент](agent/README.md) — план, локальный прогон, критерии VERIFY, LLM API и передача результатов ML-команды. Код модуля: [agent/](../agent/README.md).
- [PDF](pdf/README.md) — подготовка документов, Docker, пакетная обработка, PostgreSQL и качество текста.
- [Проверка сценария](verification.md) — демо-карточки и путь через страницу знакомства.
- [Схема](architecture.md), [OpenAPI](openapi.md), [модель данных](data-model.md), [браузерный прогон](e2e.md) — заготовки, содержимого ещё нет.

Файлы сдачи в корне репозитория, не карта полей: [README.md](../README.md), [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES), `compose.yaml` (заготовка без сервисов), `backend/requirements.lock`, `frontend/package-lock.json`. Хеш замороженной версии туда не подставлен.

Перед push и pull request из корня репозитория запускается `just project-check`: линтеры и типы Python и TypeScript, тесты API, агента, страниц и PDF-модуля, а также сборка фронтенда. Агент разработки читает это из `AGENTS.md` в корне.
