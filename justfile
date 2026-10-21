# Перед push и pull request из корня репозитория: just
#
# Нужны программа just, виртуальное окружение .venv
# (pip install -r backend/requirements-dev.txt)
# и зависимости фронтенда (cd frontend && npm install).

# Все проверки: тесты API, тесты страниц и сборка фронтенда
default: check

# Тесты API, тесты страниц и сборка фронтенда
check: test-backend test-frontend build

# Тесты JSON API
test-backend:
    cd backend && ../.venv/bin/python -m pytest

# Тесты страниц
test-frontend:
    cd frontend && npm test

# Сборка страниц: проверка типов и production-бандл
build:
    cd frontend && npm run build
