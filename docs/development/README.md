# Разработка репозитория

- [Участие в разработке](../../CONTRIBUTING.md) — ветки, PR и границы компонентов.
- [План улучшений репозитория](repository-roadmap.md) — этапы и критерии готовности.
- [Архитектурные решения](../decisions/README.md).
- [Проверки](../e2e.md), [ручной сценарий](../verification.md).

## Подготовка текущего окружения

Нужны Python 3.12.7, Node.js 22, `just`, `uv`; для полного приложения — Docker Compose v2.
Из корня отдельного worktree:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r backend/requirements.lock
cd frontend
npm ci
cd ..
uv sync --frozen --project pdf_ingestion
just project-check
```

Не передавайте рабочий `APP_DATABASE_URL` тестам. SQL-наборы используют отдельные
`*_TEST_DATABASE_URL`; текущие условия пропуска описаны в [проверках](../e2e.md).
Полная демонстрация запускается существующей командой `bash ops/start.sh`.

Планы и исторические отчёты обозначены в [карте документации](../README.md).
Результат старого прогона не подтверждает состояние текущей версии.
