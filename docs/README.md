# Документация

- [Фронтенд](frontend/README.md) — как устроены страницы и какой JSON они ждут от карточек и от агента.
- [Бэкенд](backend/README.md) — пока почти пусто: API ещё заглушка, контракт полей описан на стороне фронтенда.
- [Проверка сценария](verification.md) — демо-карточки и путь через страницу знакомства.
- [Схема](architecture.md), [OpenAPI](openapi.md), [модель данных](data-model.md), [браузерный прогон](e2e.md) — заготовки, содержимого ещё нет.

Файлы сдачи в корне репозитория, не карта полей: [README.md](../README.md), [THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES), `compose.yaml` (заготовка без сервисов), `backend/requirements.lock`, `frontend/package-lock.json`. Хеш замороженной версии туда не подставлен.

Перед push и pull request из корня репозитория запускается `just project-check`: линтеры и типы Python и TypeScript, тесты API, тесты страниц и сборка фронтенда. Агент разработки читает это из `AGENTS.md` в корне.
