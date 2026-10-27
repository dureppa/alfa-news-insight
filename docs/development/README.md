# Разработка репозитория

- [Участие в разработке](../../CONTRIBUTING.md) — ветки, PR и границы компонентов.
- [План улучшений репозитория](repository-roadmap.md) — этапы и критерии готовности.
- [Итоги и проверка](completion-report.md) — слитые PR, публикация образов и условия реального CD.
- [Выпуск образов](releases.md) — проверенный main SHA, GHCR и runtime lock.
- [Включение автодеплоя](automatic-delivery.md) — существующий сервер и автоматическая цепочка main.
- [Настройки GitHub](github-settings.md) — обязательный CI и правила слияния.
- [Архитектурные решения](../decisions/README.md).
- [Проверки](../e2e.md), [ручной сценарий](../verification.md).

## Подготовка текущего окружения

Нужны Python 3.12.7, Node.js 22, `just`, `uv`, Docker Compose v2 и Chromium Playwright.
Из корня отдельного worktree:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.lock
cd frontend
npm ci
npx playwright install chromium
cd ..
uv sync --frozen --project pdf_ingestion
just project-check
```

Те же действия автоматизированы: `just setup`. Команда использует Python 3.12,
устанавливает корневой lock через pip, frontend через `npm ci`, Chromium Playwright,
PDF через `uv sync --frozen`. Для Linux дополнительно нужны системные библиотеки:
из `frontend/` выполните `npx playwright install --with-deps chromium`.
`just doctor` проверяет инструменты, зависимости и доступность Docker. Локальный Node
может быть новее 22; в CI и Docker используется 22. `just dev` запускает API и Vite,
Ctrl-C завершает оба процесса. Эти команды не загружают рабочий `.env`.

## Изолированные SQL-проверки

```bash
just project-check-sql
just test-db-down
```

Первая команда поднимает `ops/compose.test.yaml`, создаёт пять отдельных `_test` БД,
подключает существующие SQL-наборы и выполняет `just project-check`.
Приложение и тесты используют разные Compose-проекты; имя тестового проекта зависит
от пути worktree, порт выделяется Docker только на `127.0.0.1`.
Для ручной диагностики: `just test-db-up`, затем загрузите сгенерированный файл:

```bash
set -a
. .test-env/database.env
set +a
```

Файл содержит только подключения к одноразовым тестовым БД и исключён из Git/Docker.
`project-check-sql` исключает из дочернего окружения рабочие `APP_DATABASE_URL`,
`RECOMMENDATIONS_DATABASE_URL` и ключ LLM. Базы остаются после прогона для диагностики;
`test-db-down` удаляет только контейнеры и volumes тестового проекта этого worktree.

## Браузерные сценарии

`just test-e2e` собирает два образа и запускает `ops/compose.e2e.yaml` в отдельном
проекте этого worktree. Проверяется production-бандл за nginx, два настоящих API
(память и PostgreSQL) и Chromium. Порты только loopback, БД одноразовая, внешние
сборщики и LLM отключены. Используются существующие демо-карточки и неизменённые
строки вложенных CSV для восьми существующих компаний: все их строки профилей,
отделения и связанные платежи. Подмножество готовится в `.test-env/e2e-catalog`
и монтируется только в тестовый API; исходные CSV и рабочий импорт не меняются.
После прогона контейнеры и volumes удаляются; логи, JUnit, HTML, trace и скриншоты
ошибок остаются в `test-results/`. Команда включена в `just project-check`.

Не передавайте рабочий `APP_DATABASE_URL` тестам. SQL-наборы используют отдельные
`*_TEST_DATABASE_URL`; текущие условия пропуска описаны в [проверках](../e2e.md).
Полная демонстрация запускается существующей командой `bash ops/start.sh`.

Планы и исторические отчёты обозначены в [карте документации](../README.md).
Результат старого прогона не подтверждает состояние текущей версии.
