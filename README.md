# alfa-news-insight

Персональные бизнес-инсайты из новостей и аналитики банка.

## Компоненты

- [`pdf_ingestion/`](pdf_ingestion/README.md) — подготовка PDF к импорту.
- `agent/` — каталог будущего агентного компонента.

## Запуск PDF-парсера

Для команды основной способ запуска — Docker: Python, Tesseract и Ghostscript
устанавливаются внутри образа. Нужны Docker с Compose и локальный PDF.

[Пошаговая инструкция: сборка, обработка PDF и проверки](docs/pdf-docker.md).

[Соглашение о коммитах](docs/commits.md).
