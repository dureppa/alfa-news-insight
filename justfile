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
project-check: lint typecheck test-backend test-agent test-recommendations test-frontend test-pdf build

# То же, что project-check
check: project-check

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
    cd backend && ../.venv/bin/python -m pytest

# Контракты и программная проверка агента; API-ключ не нужен.
# SQL-тестам дополнительно нужен AGENT_TEST_DATABASE_URL отдельной тестовой БД.
test-agent:
    .venv/bin/python -m pytest agent/tests

# Рекомендации без сети; SQL-проверки включаются через RECOMMENDATIONS_TEST_DATABASE_URL.
test-recommendations:
    .venv/bin/python -m pytest recommendations/tests

# Тесты страниц. Vitest сам берёт все файлы frontend/tests.
test-frontend:
    cd frontend && npm test

# PDF-тесты в отдельном окружении с зафиксированными зависимостями.
# SQL-тестам дополнительно нужен PDF_TEST_DATABASE_URL тестовой БД.
test-pdf:
    uv run --frozen --project pdf_ingestion python -m unittest discover -s pdf_ingestion/tests -v

# Сборка страниц: проверка типов и production-бандл
build:
    cd frontend && npm run build
