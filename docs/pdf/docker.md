# Запуск PDF-парсера через Docker

Нужны Docker Engine с Compose v2 или Docker Desktop с запущенным движком.
На Windows команды ниже выполняются в WSL с включённой интеграцией Docker Desktop.
Python, uv, Tesseract и Ghostscript на компьютере участника не требуются.
Все команды выполняются из корня репозитория.

## 1. Собрать образ

```bash
docker version
docker compose version
docker compose -f pdf_ingestion/compose.pdf.yaml build pdf-parser
```

Для первой сборки нужен интернет: скачиваются базовые образы, системные пакеты
и Python-зависимости. Следующие сборки используют Docker cache. Обработка PDF
после сборки выполняется без сети.

`pdf_ingestion/Dockerfile` устанавливает приложение из `uv.lock` с проверкой
`--locked`. Python 3.12.14 и uv 0.12.1 закреплены версиями и digest образов.
Системные пакеты устанавливаются из Debian 13; их версии могут меняться при
пересборке. Это воспроизводимое окружение установки, а не побайтово идентичная
сборка всех системных пакетов. Версия Tesseract попадает в `document.json`.

В runtime-образ входят пакет парсера, Tesseract с `rus`, `eng`, `osd`,
Ghostscript и шрифты Noto. uv и кеш загрузок остаются в build-стадии.
Контекст сборки ограничен `pdf_ingestion/` и allowlist в `.dockerignore`:
банковские PDF, результаты, `.venv` и остальные компоненты приложения в него
не передаются.

## 2. Подготовить вход и выход

```bash
mkdir -p pdf_ingestion/data/input pdf_ingestion/data/output
export PDF_UID="$(id -u)"
export PDF_GID="$(id -g)"
```

UID/GID позволяют записывать результаты от имени текущего пользователя,
в том числе на Linux. Выполняйте команды в одной сессии терминала.
По умолчанию контейнер использует непривилегированного пользователя `1000:1000`.
Каталоги создаются на компьютере заранее: Compose не создаёт их автоматически
от root и сообщает ошибку при неправильном пути.

Скопируйте свой файл, заменив путь к нему:

```bash
cp "/путь/к/своему отчету.pdf" pdf_ingestion/data/input/report.pdf
```

Копирование под именем `report.pdf` необязательно: можно оставить своё имя и
использовать его в команде. В метаданные попадёт имя файла из входного каталога.
Исходники и результаты в `pdf_ingestion/data/` исключены из Git.

## 3. Обработать PDF

```bash
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm pdf-parser \
  /input/report.pdf --output-dir /output/report
```

Входной каталог подключён к `/input` только для чтения. Каталог результатов
подключён к `/output` для записи. Результат остаётся на компьютере после удаления
контейнера:

```text
pdf_ingestion/data/output/report/
    source.pdf
    searchable.pdf
    document.json
```

`/output/report` должен быть новым: существующий каталог не перезаписывается.
Для следующего эксперимента используйте, например, `/output/report-2`.
Успешный запуск выводит число страниц, количество предупреждений проверки
и `review_status=unreviewed`. В JSON версии 2 добавлено поле `quality`;
[разбор правил](quality.md). Исходный текст страниц сохраняется.
Путь в сообщении CLI относится к контейнеру; папка на компьютере указана выше.

Необязательные метаданные передаются обычными аргументами:

```bash
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm pdf-parser \
  /input/report.pdf --output-dir /output/report-with-metadata \
  --title "Подтверждённое название отчёта" \
  --published-at 2026-09-11
```

Подставьте подтверждённую дату или опустите аргумент. Ссылка задаётся через
`--source-url`; она сохраняется в JSON и не скачивается. Неизвестные метаданные
остаются `null`. Распознанные числа и порядок текста нужно сверить с оригиналом:
успех запуска не подтверждает точность OCR или разбор таблиц.

## 4. Проверить образ и тесты

```bash
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm pdf-parser --help
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm --entrypoint tesseract pdf-parser --version
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm --entrypoint tesseract pdf-parser --list-langs
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm --entrypoint gs pdf-parser --version
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm --entrypoint python pdf-parser \
  -m unittest discover -s /opt/parser-tests -v
```

В списке языков должны быть `rus`, `eng`, `osd`; без БД ожидаются 52 успешных
unit-теста и 13 пропущенных интеграционных тестов PostgreSQL.
[Запуск полного набора с БД](postgres.md).
Unit-тесты подменяют OCR. Реальную работу Tesseract проверяет запуск на PDF
из предыдущего раздела и сверка `searchable.pdf` / `document.json` с оригиналом.

Для просмотра числа страниц и начала текста без локального Python:

```bash
docker compose -f pdf_ingestion/compose.pdf.yaml run --rm --entrypoint python pdf-parser -c \
  'import json; from pathlib import Path; d=json.loads(Path("/output/report/document.json").read_text()); print("Страниц:", len(d["pages"])); print(d["pages"][0]["text"][:1500])'
```

Ожидаемые ошибки CLI: отсутствующий входной PDF или занятый каталог результата —
код 1; невозможная дата, например `2026-02-30`, — код 2. Compose передаёт код
завершения контейнера; в терминале он доступен через `echo $?` сразу после команды.

## Ресурсы и дальнейшее развитие

Одиночная команда обрабатывает один PDF; [пакетная команда](batch.md)
обходит каталог последовательно в одном контейнере. Tesseract и Ghostscript —
программы внутри этого контейнера, отдельные сервисы для них не запускаются.
Установка пакетов происходит при сборке, а не при каждой обработке.

По умолчанию Compose ограничивает контейнер двумя CPU и 2 GiB RAM.
`OMP_THREAD_LIMIT=1` ограничивает внутренние OpenMP-потоки OCR; существующий
пайплайн использует до четырёх рабочих процессов OCRmyPDF. Для большого PDF
при нехватке памяти можно увеличить предел перед запуском:

```bash
export PDF_MEMORY=4g
export PDF_CPUS=4.0
```

Больший лимит не добавляет ресурсы Docker VM: в Docker Desktop их должно быть
достаточно. На Mac Docker Desktop дополнительно расходует память на Linux VM.
Текущий лимит относится к одному контейнеру; число параллельных запусков пока
регулируется вручную. Очередь задач, PostgreSQL и агент в этот шаг не входят.

Для каталогов вне репозитория можно переопределить пути:

```bash
export PDF_INPUT_DIR="/абсолютный/путь/к/pdf"
export PDF_OUTPUT_DIR="/абсолютный/путь/к/результатам"
```

Оба каталога должны существовать и быть доступны Docker. Внутри контейнера
пути остаются `/input` и `/output`. Образ не зависит от старой папки Codex,
активированного локального окружения или содержимого `PATH` компьютера.

После изменения Python-кода или зависимостей пересоберите образ командой build.
Изменение входного PDF пересборки не требует. Платформа в Compose не закреплена:
Docker выбирает архитектуру компьютера; доступность базовых ARM64/AMD64 образов
не заменяет проверки самого парсера на каждой архитектуре.

Использованные инструкции: [uv в Docker](https://docs.astral.sh/uv/guides/integration/docker/),
[системные зависимости OCRmyPDF](https://ocrmypdf.readthedocs.io/en/latest/installation.html),
[bind mounts в Compose](https://docs.docker.com/reference/compose-file/services/#volumes).

## Выполненная проверка

21 октября 2026 года образ собран и проверен через Docker Desktop на macOS
Apple Silicon, контейнер Linux ARM64. Python 3.12.14, OCRmyPDF 17.13.0,
pypdf 6.21.1, Tesseract 5.5.0, Ghostscript 10.05.1.

- Все 9 unit-тестов прошли внутри образа.
- Реальный банковский `rate.pdf`: сохранены исходник, SHA256 и все четыре страницы.
- Смешанный PDF: исходный текст первой страницы сохранён, скан второй распознан,
  пустая третья страница осталась на своём месте.
- Повторная запись отказала без изменения готовых файлов; ошибки отсутствующего
  файла и даты вернули ожидаемые коды 1 и 2.
- Входной каталог действительно запрещает запись; UID/GID контейнера переопределены
  идентификаторами пользователя хоста.

Один запуск четырёхстраничного `rate.pdf` занял около 19 секунд вместе со стартом
контейнера. Наибольшее из восьми наблюдений `docker stats` — 681 MiB RAM при
лимитах 2 CPU / 2 GiB. Это выборочные наблюдения одного запуска, а не оценка
максимума для всего корпуса; память Docker VM в них не входит. `docker image ls`
показывает около 678 MB для образа в используемом Docker Desktop; build cache
и дисковое пространство VM учитываются отдельно.

Интеграционный запуск на AMD64 не выполнялся. Базовые образы имеют ARM64/AMD64
манифесты, и Compose не навязывает архитектуру, но это не заменяет отдельную
проверку на машине участника команды. Качество OCR на всём корпусе этим запуском
не измерялось.
