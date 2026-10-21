# Перед push и pull request из корня репозитория: just project-check
#
# Нужны программа just, виртуальное окружение .venv
# (pip install -r backend/requirements-dev.txt)
# и зависимости фронтенда (cd frontend && npm install).
#
# Новый набор тестов, который pytest или vitest сами не подхватят,
# добавляется отдельным рецептом и включается в project-check.

# Все проверки перед push
default: project-check

# Линтер и типы Python, тесты API, тесты страниц и сборка фронтенда
project-check: lint typecheck test-backend test-frontend build

# То же, что project-check
check: project-check

# Ruff: стиль и импорты Python
lint:
    .venv/bin/ruff check .
    .venv/bin/ruff format --check .

# mypy: аннотации и классы Pydantic
typecheck:
    .venv/bin/mypy

# Тесты JSON API. Pytest сам берёт все файлы backend/tests.
test-backend:
    cd backend && ../.venv/bin/python -m pytest

# Тесты страниц. Vitest сам берёт все файлы frontend/tests.
test-frontend:
    cd frontend && npm test

# Сборка страниц: проверка типов и production-бандл
build:
    cd frontend && npm run build
