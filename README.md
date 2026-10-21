# alfa-news-insight

Персональные бизнес-инсайты из новостей и аналитики банка.

## Компоненты

- [`pdf_ingestion/`](pdf_ingestion/README.md) — подготовка PDF и импорт готового результата в PostgreSQL.
- `agent/` — каталог будущего агентного компонента.

[План агента для MVP: инструменты, сценарий и порядок реализации](docs/agent-mvp-plan.md).

## Запуск PDF-парсера

Для команды основной способ запуска — Docker: Python, Tesseract и Ghostscript
устанавливаются внутри образа. Нужны Docker с Compose и локальный PDF.

[Пошаговая инструкция: сборка, обработка PDF и проверки](docs/pdf-docker.md).

[Следующий шаг: загрузка готового JSON в PostgreSQL без повторного OCR](docs/pdf-postgres.md).

[Дневник возможных интеграций с Альфа-Банком](docs/integration-diary.md) —
сценарии для обсуждения и защиты.

[Соглашение о коммитах](docs/commits.md).
