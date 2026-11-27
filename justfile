# Перед push и pull request из корня репозитория: just project-check
#
# Нужны программа just, виртуальное окружение .venv
# (pip install -r backend/requirements-dev.txt)
# uv для окружения PDF-модуля
# и зависимости фронтенда (cd frontend && npm install).
#
# Новый набор тестов, который pytest или vitest сами не подхватят,
# добавляется отдельным рецептом и включается в project-check.

# Все проверки перед push
default: project-check

# Линтеры и типы Python и TypeScript, тесты API, тесты страниц и сборка фронтенда
project-check: publication-check lint typecheck test-backend test-agent test-recommendations test-frontend test-pdf build test-e2e

# То же, что project-check
check: project-check

# Подготовить закреплённые зависимости; .env не перезаписывается.
setup:
    python3.12 ops/devtools.py setup

# Проверить инструменты, зависимости и Docker.
doctor:
    python3.12 ops/devtools.py doctor

# API и Vite; Ctrl-C останавливает оба процесса.
dev:
    .venv/bin/python ops/devtools.py dev

# PostgreSQL отдельного worktree, динамический loopback-порт, только *_test БД.
test-db-up:
    .venv/bin/python ops/devtools.py test-db-up

test-db-down:
    .venv/bin/python ops/devtools.py test-db-down

# Полный прогон с реальными SQL-хранилищами и backup/restore.
project-check-sql:
    .venv/bin/python ops/devtools.py check-sql

# APP_DATABASE_URL должен быть задан явно; status не меняет схему.
migration-status:
    .venv/bin/python -m backend.migrations status

migrate:
    .venv/bin/python -m backend.migrations apply

# Ruff и ESLint: стиль и импорты. Ruff format и Prettier: оформление.
lint:
    .venv/bin/ruff check .
    .venv/bin/ruff format --check .
    cd frontend && npm run lint
    cd frontend && npm run format:check

# mypy для Python и tsc для страниц
typecheck:
    .venv/bin/mypy
    cd frontend && npm run typecheck

# Тесты JSON API. Pytest сам берёт все файлы backend/tests.
test-backend:
    cd backend && ../.venv/bin/python -m pytest --junitxml=../test-results/backend.xml

# Контракты и программная проверка агента; API-ключ не нужен.
# SQL-тестам дополнительно нужен AGENT_TEST_DATABASE_URL отдельной тестовой БД.
test-agent:
    .venv/bin/python -m pytest agent/tests --junitxml=test-results/agent.xml

# Рекомендации без сети; SQL-проверки включаются через RECOMMENDATIONS_TEST_DATABASE_URL.
test-recommendations:
    .venv/bin/python -m pytest recommendations/tests --junitxml=test-results/recommendations.xml

# Тесты страниц. Vitest сам берёт все файлы frontend/tests.
test-frontend:
    cd frontend && npm test -- --reporter=default --reporter=junit --outputFile=../test-results/frontend.xml

# PDF-тесты в отдельном окружении с зафиксированными зависимостями.
# SQL-тестам дополнительно нужен PDF_TEST_DATABASE_URL тестовой БД.
test-pdf:
    uv run --frozen --project pdf_ingestion python -m unittest discover -s pdf_ingestion/tests -v

# Сборка страниц: проверка типов и production-бандл
build:
    cd frontend && npm run build

# Настоящий Chromium → nginx → API; отдельный сценарий сохраняет данные в PostgreSQL.
test-e2e:
    .venv/bin/python -m ops.e2e

# Only current publishable files; remote history is reviewed separately.
publication-check:
    .venv/bin/python -m ops.publication
