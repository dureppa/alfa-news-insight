# Alfa News Insight

Демонстрационный интерфейс новостной аналитики для бизнеса. Страница показывает карточки и готовый разбор. Поиска новостей, базы и новостного агента в этом репозитории нет: API отдаёт заглушку из памяти процесса.

Репозиторий: `dureppa/alfa-news-insight`. Ветка разработки страниц и API — `frontend`.

## Что уже работает

- Регистрация и вход. Аккаунты живут в памяти процесса и пропадают после перезапуска.
- Лента карточек и страница разбора. Число карточек не фиксировано: страница рисует весь список из API.
- Ссылка на источник, заранее подготовленные уточнения и оценка «полезно / не полезно».

Контракт полей карточки и разбора описан в [docs/frontend/README.md](docs/frontend/README.md). Здесь он не дублируется.

## Архитектура

Браузер открывает страницы на React. Запросы идут через `fetch` на `/api`. FastAPI читает демонстрационные карточки из `backend/stubs.py` и аккаунты из памяти. Базы нет.

Локально Vite на порту 5173 пересылает `/api` на `127.0.0.1:8000`. В Docker nginx в образе страниц пересылает `/api` на сервис `backend:8000`.

Схема в картинке ещё не нарисована: [docs/architecture.md](docs/architecture.md).

Папка `agent/` — пустая заготовка новостного агента. Инструкции агенту разработки лежат в `AGENTS.md`, не в `agent/`.

## Что нужно для запуска

- Python 3.12.7. Версия записана в `.python-version`.
- Node.js 22 для образа страниц. Версия записана в `.nvmrc` и в `frontend/package.json` (`engines`). Локально `npm` может стоять на другой текущей версии: проверка `just project-check` от этого не требует смены глобального Node.
- Для локального прогона: `just` и виртуальное окружение `.venv`.
- Для одного воспроизводимого запуска: Docker Compose. Отдельных сервисов, кроме страниц и API, нет.

Переменных окружения нет. Секрет сессии — строка `dev-only-alfa-news-insight` в `backend/app.py`. Это метка только для разработки, не секрет продакшена. Файл `.env` не используется.

## Локальный запуск

Из корня репозитория:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
cd frontend && npm install && cd ..
```

Два процесса:

```bash
.venv/bin/uvicorn backend.app:app --reload --host 127.0.0.1 --port 8000
```

```bash
cd frontend && npm run dev
```

Сайт: `http://127.0.0.1:5173`. API: `http://127.0.0.1:8000`.

Перед push и pull request:

```bash
just project-check
```

Команда гоняет Ruff, mypy, ESLint, Prettier, `tsc`, тесты API, тесты страниц и сборку фронтенда.

## Один запуск в Docker

```bash
docker compose up --build
```

Страницы: `http://127.0.0.1:8080`. API напрямую: `http://127.0.0.1:8000`. Сервис API в compose называется `backend`: так его ищет nginx.

Образы по отдельности, если compose не нужен:

```bash
docker build -t alfa-news-insight-backend backend
docker build -t alfa-news-insight-frontend frontend
```

Образ API ставит только `backend/requirements.txt`. Полное дерево пакетов из `.venv`, включая инструменты разработки, лежит в `backend/requirements.lock`.

## Компоненты

- Страницы: React, React Router, TypeScript, Vite. В образе их отдаёт nginx 1.27.
- API: FastAPI, Pydantic, Uvicorn, Starlette SessionMiddleware, itsdangerous.
- Проверки: pytest и httpx для API, Vitest для страниц, Ruff и mypy для Python, ESLint, Prettier и `tsc` для страниц.

Сторонние компоненты перечислены в [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES). Внешней модели, датасета и живой ленты новостей нет.

## Как проверить сценарий

Тестового заранее созданного аккаунта нет. Подойдёт любая регистрация: пароль не короче 6 символов, команда `team-1` или `team-2`, направление `finance`, `management` или `risk`.

Демо-карточки: `rate`, `duty`, `esg`. Данные и путь по экранам: [docs/verification.md](docs/verification.md).

Живое описание API открывается вместе с процессом: `http://127.0.0.1:8000/docs`. Отдельный файл OpenAPI в репозиторий не положен: [docs/openapi.md](docs/openapi.md).

## Что ещё не подготовлено

Пустые заготовки, без выдуманного содержания:

- [docs/architecture.md](docs/architecture.md) — схема.
- [docs/openapi.md](docs/openapi.md) — сохранённая спецификация.
- [docs/data-model.md](docs/data-model.md) — модель данных помимо контракта полей.
- [docs/e2e.md](docs/e2e.md) — сквозной прогон в браузере.

## Сдача жюри

Сейчас сдача не идёт. К дедлайну в описании сдачи нужно указать хеш коммита или тег. Коммиты после этой отметки не учитываются.

До сдачи аккаунту жюри `alfa-hack-2026` нужен доступ к репозиторию, если он закрытый.
