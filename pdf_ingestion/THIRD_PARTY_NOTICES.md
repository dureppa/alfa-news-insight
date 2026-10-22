# Сторонние компоненты подготовки PDF

| Компонент | Версия в первом шаге | Назначение и источник |
|---|---|---|
| OCRmyPDF | 17.13.0 | Оркестрация OCR и поисковый PDF: https://github.com/ocrmypdf/OCRmyPDF |
| pypdf | 6.21.1 | Постраничное извлечение текста и чтение PDF: https://github.com/py-pdf/pypdf |
| pikepdf | 10.17.0 | Проверка наличия страниц движком OCR до запуска; также зависимость OCRmyPDF: https://github.com/pikepdf/pikepdf |
| Psycopg / psycopg-binary | 3.3.6 | Драйвер PostgreSQL для импорта; бинарная сборка включает libpq: https://www.psycopg.org/psycopg3/docs/basic/install.html |
| PostgreSQL | Docker-проверка 17.11; digest в compose.pdf-db.yaml рядом с этим файлом | Хранение подготовленных документов: https://hub.docker.com/_/postgres |
| Tesseract | Локально 5.5.3; Docker-проверка 5.5.0 | Системный движок OCR, языки rus/eng: https://github.com/tesseract-ocr/tesseract |
| Ghostscript | Локально 10.08.0; Docker-проверка 10.05.1 | Системная зависимость окружения OCR: https://ghostscript.com/ |
| Python / Debian | Docker: Python 3.12.14, Debian 13; digest в Dockerfile | Основа образа: https://hub.docker.com/_/python |
| uv | Docker build: 0.12.1, digest в Dockerfile | Управление зависимостями и запуск: https://github.com/astral-sh/uv |

Полный состав и версии Python-зависимостей находятся в `uv.lock`. Лицензии,
условия использования и сведения об авторах сохраняются в соответствующих
upstream-проектах и метаданных установленных пакетов; этот список не заменяет их.
Системные языковые данные устанавливаются отдельно и не включены в Git.

В репозитории нет банковских PDF или распознанных текстов. Автоматические тесты
создают синтетические документы. При локальной ручной проверке использовались
предоставленные командой материалы банка из задания. Компонент не отправляет
PDF во внешние AI-сервисы и не использует генеративную LLM.

В Docker системные Tesseract, Ghostscript и языки rus/eng/osd устанавливаются
через apt; шрифты предоставляет пакет `fonts-noto-core`. Версии системных пакетов
зависят от репозитория Debian на момент сборки. Команды проверки версий приведены
в [инструкции Docker](../docs/pdf/docker.md); версия Tesseract также сохраняется
в JSON каждого подготовленного документа. Сборка использует существующий
`uv.lock` и не обновляет Python-зависимости.
