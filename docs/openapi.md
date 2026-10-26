# OpenAPI

Источник схемы — маршруты FastAPI в `backend/app.py` и Pydantic-модели
`backend/models.py` (часть входных моделей пока объявлена в `app.py`).
Большой статический дамп в репозитории не хранится.

У запущенного локального API:

- Swagger UI: `http://127.0.0.1:8000/docs`.
- ReDoc: `http://127.0.0.1:8000/redoc`.
- JSON схемы: `http://127.0.0.1:8000/openapi.json`.

Это адреса backend, не страниц Vite или nginx: прокси страниц пересылает только `/api`.
JSON использует camelCase через alias, поля Python — snake_case.
Базовая модель запрещает лишние поля и неизменяема.

Живая схема включает совместимые `/api/login`, `/api/register`, `/api/me`,
`/api/logout`, хотя нынешние страницы не используют вход по почте и паролю.
Рабочий интерфейс создаёт демонстрационный профиль через `/api/profile`.

SSE `GET /api/insights/{id}/live` имеет `response_model=None`:
JSON-события и `X-Analysis: pending` / `ready` / `preview` описаны в [контракте UI](frontend/README.md).
OpenAPI также не заменяет описание прикладных JSON-ошибок `{"error": "..."}`,
частичного чтения ответов клиентом и встроенных ограничений прототипа.

[Список API и коды ошибок](backend/README.md), [сценарий проверки](verification.md).

В элементах `fields` карточки допускается `sourceName.href`; новый `impactReason` поясняет персональный тип и условия. Оба дополнения совместимы с прежними ответами.
