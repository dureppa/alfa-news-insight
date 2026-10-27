# Выпуск проверенных образов

После выпуска можно выбрать его run ID в [управляемом развёртывании](../backend/deployment.md).

Workflow **Publish verified images** автоматически запускается после успешного
Repository CI для push текущего `main`; устаревший CI, PR и fork пропускаются.
Он также запускается вручную с полным SHA коммита `main`.
Runner проверяет принадлежность истории `origin/main` и успешный **Repository CI**
именно для push этого SHA в main. Успешный PR-прогон сам по себе недостаточен.

```bash
gh workflow run release.yml -f commit=ПОЛНЫЙ_SHA_ПРОВЕРЕННОГО_MAIN
```

Собираются Linux amd64 образы `ghcr.io/dureppa/alfa-news-insight/backend` и `frontend`.
Тег `sha-<commit>` при повторе переиспользуется с проверкой встроенной revision;
манифест содержит неизменяемые `@sha256:...` ссылки. В `release-<commit>` на 90 дней
сохраняются `release.json`, соответствующие этому коммиту Compose и backup/restore.
В JSON: SHA, CI URL, платформа, отпечаток SQL/контракта схемы и digest обоих образов.

Публикация использует только временный `GITHUB_TOKEN` job с `packages: write`;
локальный ключ LLM и серверные секреты не нужны. GHCR-пакеты приватного проекта
не становятся публичными из-за workflow. Для запуска на сервере нужен доступ
Docker к приватным пакетам; он настраивается вне Git.

## Воспроизводимость

Базовые Python 3.12.7, Node 22 и nginx закреплены digest. API устанавливает
`backend/requirements-runtime.lock` с `pip --require-hashes`; dev-инструментов
в нём нет. Полное окружение разработки остаётся в `backend/requirements.lock`.
Node использует `npm ci`, PDF — отдельный `uv.lock`.

При изменении Python-зависимостей сначала обновите прямые списки и снимок `.venv`
по `AGENTS.md`, затем получите runtime lock:

```bash
uv pip compile --universal --python-version 3.12 --constraint backend/requirements.lock \
  --generate-hashes --no-header --output-file backend/requirements-runtime.lock backend/requirements.txt
```

Runtime lock универсален по markers; Linux не устанавливает отмеченные Windows
или Emscripten-пакеты. Обновления базовых образов и зависимостей проходят отдельный
PR, полный прогон и пересборку. Digest фиксирует входы сборки; идентичность бинарного
образа при независимой повторной сборке не заявляется. Развёртывание использует
сохранённый digest конкретного выпуска.
