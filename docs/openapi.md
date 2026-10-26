# OpenAPI

`GET /api/insights/{id}/share` возвращает Pydantic-модель `InsightShare` с полем
`path`. GET разбора и `/live` принимают `shared: boolean` (по умолчанию `false`)
для персонального анализа общей ссылки в профиле получателя. Полный контракт,
ошибки и путь через форму знакомства описаны в [контракте UI](frontend/README.md).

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
Потоковые POST `/api/insights/{id}/chat/messages` и
`/api/groups/{id}/chat/messages` также имеют `response_model=None`. Формы
ChatSendIn/ChatHistory/ChatTurn и GET/stop присутствуют в живой схеме; события
`accepted`/`delta`/`done`/`error` описаны в контракте UI и [chat.md](backend/chat.md).
Совместимый `/meeting` в схеме не означает, что его использует интерфейс.
OpenAPI также не заменяет описание прикладных JSON-ошибок `{"error": "..."}`,
частичного чтения ответов клиентом и встроенных ограничений прототипа.

[Список API и коды ошибок](backend/README.md), [сценарий проверки](verification.md).

В элементах `fields` карточки допускается `sourceName.href`; новый `impactReason` поясняет персональный тип и условия. Оба дополнения совместимы с прежними ответами.


[Показы карточек, продуктовые метрики и регулярный мониторинг](recommendations/monitoring.md): пакетный `/api/insights/events`, необязательные `requestId`/`sourceId`, ежедневный отчёт PostgreSQL. Сбор и проверка очереди каждые пять минут; новый ранкер остаётся выключенным после контрольного сравнения.

У `/live` есть необязательный `manual: boolean = false`: явный разбор подготовленной
публичной статьи для компании и направления текущего профиля вне отбора.
Ошибки до SSE: 401 без компании, 403 при другом направлении, 404 для недоступной
статьи. События потока и схема `Insight` прежние; [подробности](backend/README.md).

Формы HTTP/SSE ответов не изменились: новые технические причины идут в существующем
`message` события `error` или `ChatTurn.error`. `answer` чата может содержать
проверенные маркеры `[1]`…`[n]` по порядку существующего `evidence`.
