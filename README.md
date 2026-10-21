# Alfa News Insight

Демонстрационный интерфейс новостной аналитики для бизнеса. Страница показывает карточки и готовый разбор. API карточек пока отдаёт заглушку из памяти процесса; поиск новостей и новостной агент к нему не подключены. Отдельный модуль `pdf_ingestion/` уже подготавливает банковские PDF и сохраняет результаты в PostgreSQL, но его данные пока не используются демо-API.

Репозиторий: `dureppa/alfa-news-insight`. Ветка разработки страниц и API — `frontend`.

## Что уже работает

- Регистрация и вход. Аккаунты живут в памяти процесса и пропадают после перезапуска.
- Лента карточек и страница разбора. Число карточек не фиксировано: страница рисует весь список из API.
- Ссылка на источник, заранее подготовленные уточнения и оценка «полезно / не полезно».
- Отдельная подготовка PDF: постраничный текст, предупреждения качества, пакетная обработка и импорт в PostgreSQL с переиспользованием результатов.

Контракт полей карточки и разбора описан в [docs/frontend/README.md](docs/frontend/README.md). Здесь он не дублируется.

## Архитектура

Браузер открывает страницы на React. Запросы идут через `fetch` на `/api`. FastAPI читает демонстрационные карточки из `backend/stubs.py` и аккаунты из памяти. Демо-API БД не использует. Отдельные PDF-команды работают со схемой `pdf_ingestion` в PostgreSQL.

Локально Vite на порту 5173 пересылает `/api` на `127.0.0.1:8000`. В Docker nginx в образе страниц пересылает `/api` на сервис `backend:8000`.

Схема в картинке ещё не нарисована: [docs/architecture.md](docs/architecture.md).

В [`agent/`](agent/README.md) реализованы внутренние контракты, проверка ссылок на основания и решений после VERIFY. Подключение LLM, поиска и выдачи карточек ещё предстоит. Инструкции агенту разработки лежат в `AGENTS.md`, не в `agent/`.

## Что нужно для запуска

- Python 3.12.7. Версия записана в `.python-version`.
- Node.js 22 для образа страниц. Версия записана в `.nvmrc` и в `frontend/package.json` (`engines`). Локальный Node может быть 25: проверка `just project-check` от этого не требует смены глобального Node.
- Для локального прогона: `just`, `uv` для окружения PDF-модуля и виртуальное окружение `.venv` для backend.
- Docker используется для подготовки PDF и PostgreSQL через `compose.pdf.yaml` и `compose.pdf-db.yaml`. Образы страниц и API собираются по отдельности; общего проверенного запуска frontend/API через Compose пока нет.

Демонстрационный backend не читает `.env` и не требует переменных окружения. Секрет сессии — строка `dev-only-alfa-news-insight` в `backend/app.py`. Это метка только для разработки, не секрет продакшена. Для PDF и PostgreSQL параметры задаются через `.env` по образцу `.env.example`; инструкции и переменные описаны в [документации импорта](docs/pdf-postgres.md).

## Локальный запуск

Из корня репозитория:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements.lock
cd frontend && npm ci && cd ..
```

`backend/requirements.lock` — полное дерево из `.venv`: прямые пакеты API, транзитивные зависимости и инструменты разработки. Образ API этот файл не ставит. Списки прямых зависимостей без полного дерева — `backend/requirements.txt` и `backend/requirements-dev.txt`. В образ API входит только `requirements.txt`, без ruff и mypy.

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

Команда гоняет Ruff, mypy, ESLint, Prettier, `tsc`, тесты API, тесты агента, тесты страниц, тесты PDF-модуля и сборку фронтенда. `uv` создаёт отдельное окружение PDF по его lock-файлу. SQL-тесты PDF пропускаются без `PDF_TEST_DATABASE_URL`; их запуск на отдельной тестовой БД описан в [документации импорта](docs/pdf-postgres.md).

## Образы Docker

Проверенного общего запуска страниц и API одной командой пока нет. `compose.yaml` — заготовка без сервисов: `docker compose up` его не поднимает. Перед сдачей этот файл нужно заменить одним проверенным способом запустить frontend и backend. Сервис API в этом способе должен называться `backend`: nginx в образе страниц пересылает `/api` на `backend:8000`.

Сейчас образы собираются по отдельности и общим запуском не связаны:

```bash
docker build -t alfa-news-insight-backend backend
docker build -t alfa-news-insight-frontend frontend
```

Образ API ставит только `backend/requirements.txt`. Полное дерево пакетов из `.venv`, включая инструменты разработки, лежит в `backend/requirements.lock`. Рабочий локальный запуск — два процесса выше, не эти образы.

## Компоненты

- Страницы: React, React Router, TypeScript, Vite. В образе их отдаёт nginx 1.27.
- API: FastAPI, Pydantic, Uvicorn, Starlette SessionMiddleware, itsdangerous.
- [`agent/`](agent/README.md): контракты анализа на Pydantic и программная проверка оснований; `just test-agent` запускает проверки без LLM.
- [`pdf_ingestion/`](pdf_ingestion/README.md): OCRmyPDF, Tesseract, Ghostscript и PostgreSQL для отдельной подготовки и хранения документов.
- Проверки: pytest и httpx для API, Vitest для страниц, Ruff и mypy для Python, ESLint, Prettier и `tsc` для страниц.

Сторонние компоненты frontend/API перечислены в [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES), PDF-модуля — в [pdf_ingestion/THIRD_PARTY_NOTICES.md](pdf_ingestion/THIRD_PARTY_NOTICES.md). Генеративная LLM и живая лента новостей пока не подключены. PDF-модуль использует локальный OCR; исходные документы и результаты обработки в Git не включены.

## Запуск PDF-парсера

Для команды основной способ запуска — Docker: Python, Tesseract и Ghostscript
устанавливаются внутри образа. Команды подготовки и импорта запускаются отдельно;
они пока не подключены к регистрации, карточкам и API демонстрационного интерфейса.

- [Сборка образа, обработка PDF и проверки](docs/pdf-docker.md).
- [Загрузка готового JSON в PostgreSQL без повторного OCR](docs/pdf-postgres.md).
- [Пакетная подготовка: локальный кеш или проверка PostgreSQL перед OCR](docs/pdf-batch.md).

Для PDF используются `compose.pdf.yaml` и `compose.pdf-db.yaml`. Они не заменяют
заготовку `compose.yaml` для будущего общего запуска frontend/API.

[План агента для MVP: инструменты, сценарий и порядок реализации](docs/agent-mvp-plan.md).
[Дневник возможных интеграций с Альфа-Банком](docs/integration-diary.md).
[Соглашение о коммитах](docs/commits.md).

## Как проверить сценарий

Отдельного файла с тестовыми данными нет. Тестового заранее созданного аккаунта тоже нет: проверяющий регистрируется в интерфейсе. Пароль не короче 6 символов, команда `team-1` или `team-2`, направление `finance`, `management` или `risk`. Три демонстрационные карточки заданы в `backend/stubs.py`.

Идентификаторы карточек: `rate`, `duty`, `esg`. Путь по экранам: [docs/verification.md](docs/verification.md).

Живое описание API открывается вместе с процессом: `http://127.0.0.1:8000/docs`. Отдельный файл OpenAPI в репозиторий не положен: [docs/openapi.md](docs/openapi.md).

## Что ещё не подготовлено

Пустые заготовки, без выдуманного содержания:

- [docs/architecture.md](docs/architecture.md) — схема.
- [docs/openapi.md](docs/openapi.md) — сохранённая спецификация.
- [docs/data-model.md](docs/data-model.md) — модель данных помимо контракта полей.
- [docs/e2e.md](docs/e2e.md) — сквозной прогон в браузере.

## Сдача жюри

Сейчас сдача не идёт. Хеш коммита или тег в материалы не подставлен. Его записывают только когда человек сказал, что версия заморожена. Коммиты после этой отметки не учитываются.

До сдачи аккаунту жюри `alfa-hack-2026` нужен доступ к репозиторию, если он закрытый. Доступ выдаёт человек.
