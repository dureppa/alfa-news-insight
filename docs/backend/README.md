# Бэкенд

API отдаёт тот же JSON, который уже читают страницы. Форма полей лежит в [документации фронтенда](../frontend/README.md) и в `frontend/src/protocol.ts`. Здесь — откуда берутся данные.

Без `APP_DATABASE_URL` всё остаётся в памяти процесса: десять демонстрационных карточек, профиль этой вкладки и ответ `GET /api/companies` с `ready: false`. Так устроены автотесты и локальный `uvicorn` без базы.

С `APP_DATABASE_URL` API пишет профиль, историю, звёзды, сердца, оценку сервиса и заявки в схему `app`. Каталог компаний читается из `recommendations.companies`. Пока снимок компаний не загружен, список по-прежнему `ready: false`.

Загрузка трёх CSV, после того как PostgreSQL запущен и в `.env` есть пароль:

```bash
python -m backend --env-file .env import-catalog /путь/к/папке
```

В папке должны лежать `df_Uid_data_hack.csv`, `df_Uid_payment_hack.csv` и `df_Fid_Uid_link_hack.csv`. Команда создаёт схемы `app` и `recommendations`, кладёт компании в модуль рекомендаций, платежи и отделения — в `app`. Повтор заменяет платежи и отделения и обновляет снимок компаний.

Лента вызывает `RecommendationService.recommend_events` для компании профиля и направления. Если событий нет, остаются десять демонстрационных карточек. Уточнение фрагмента описано в [agent.md](agent.md): пока `AGENT_ENABLED` выключен, на экране заглушка. Включённый режим вызывает `run_agent` и не подставляет позицию банка из черновика.

`GET /api/sources/{id}` для демонстрационных карточек по-прежнему читает заглушку. `POST /api/profile` создаёт нового пользователя вкладки без почты и пароля.

Общий запуск: из корня `docker compose --env-file .env up --build`. Сервис API называется `backend`. Страницы открываются на `http://127.0.0.1:8080` и пересылают `/api` на `backend:8000`. Загрузка CSV не входит в этот запуск:

```bash
docker compose --env-file .env --profile tools run --rm catalog-import
```

Перед этим `CATALOG_DIR` должен указывать на папку с тремя CSV. Порт базы по умолчанию `55432`, тот же, что у PDF. Два Compose с этим портом одновременно не поднимаются. PDF-файлы `pdf_ingestion/compose.pdf.yaml` и `pdf_ingestion/compose.pdf-db.yaml` остаются отдельными.
