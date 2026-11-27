# Включение автоматического обновления сервера

Деплой на прежний сервер остановлен. Workflow отключён в GitHub Actions,
а AUTO_DEPLOY_ENABLED задана как false. Инструкции ниже относятся к новой установке.

Цепочка: push/слияние в `main` → успешный Repository CI → Publish verified images
→ Deploy verified release. Публикация включена автоматически; серверный этап
разрешается repository variable `AUTO_DEPLOY_ENABLED=true`.

Автоматический выпуск выбирает только успешный push текущего main своего репозитория.
PR, fork, ошибка/отмена CI и устаревший SHA пропускаются. Перед SSH и перед запуском
серверного процесса дополнительно проверяется актуальность SHA. Ручные выпуск,
деплой и совместимый rollback сохраняются; ручная публикация сама по себе не
вызывает автоматический деплой. Сервер выполняет backup, миграции и readiness.

## Однократная подготовка сервера

Целевая установка задаётся переменной `DEPLOY_HOST`, подключение —
`ssh ubuntu@$DEPLOY_HOST`, каталог `/srv/alfa-news-insight`.
Read-only проверка 27 октября подтвердила Linux amd64, Python 3.12.3, Compose,
наличие PDF, чтение `.env` и запись в каталог/backup. Прямой Docker-доступ для
ubuntu и Docker login отсутствовали. Это состояние на момент проверки.

На сервере разрешите Docker для deploy-пользователя:

```bash
sudo usermod -aG docker ubuntu
```

Завершите SSH-сеанс и подключитесь заново, затем проверьте `docker info` без sudo.
Группа Docker даёт управление контейнерами и хостом; здесь используется существующий
администратор ubuntu. Под ним же авторизуйте чтение приватных образов:

```bash
docker login ghcr.io --username dureppa
```

В Password введите personal access token **classic** с доступом к образам и
правом `read:packages`. Токен не записывайте в Git и не присылайте в чат.

## Отдельный SSH-ключ для Actions

Если отдельного ключа ещё нет, на своём компьютере выполните:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/alfa_cd -C "alfa-github-actions" -N ""
ssh-copy-id -i ~/.ssh/alfa_cd.pub ubuntu@$DEPLOY_HOST
ssh -i ~/.ssh/alfa_cd -o IdentitiesOnly=yes ubuntu@$DEPLOY_HOST
```

Существующий ключ не перезаписывайте. Публичный `.pub` устанавливается на сервер;
приватный передаётся только в secret `demo`:

```bash
gh secret set DEPLOY_SSH_KEY --repo dureppa/alfa-news-insight --env demo < ~/.ssh/alfa_cd
```

Адрес, пользователь, путь и проверенная запись host key уже подготовлены
в `demo`. Их значения — по [инструкции CD](../backend/deployment.md):
`DEPLOY_HOST=<origin-hostname>`, `DEPLOY_USER=ubuntu`, `DEPLOY_PATH=/srv/alfa-news-insight`
и проверенная запись `DEPLOY_KNOWN_HOSTS`. Это не приватный deploy-ключ.

## Первый запуск и включение

Один раз выполните ручной Deploy verified release по ID успешного выпуска,
проверьте готовность приложения и `.deploy/current.json`. Затем включите
**repository variable**, а не environment variable:

```bash
gh variable set AUTO_DEPLOY_ENABLED --repo dureppa/alfa-news-insight --body true
```

В UI: Settings → Secrets and variables → Actions → Variables.
Новые изменения main после этого проходят цепочку без ручных Run workflow.
При ошибке CI/публикации серверный этап не запускается. Пока переключатель
отсутствует или равен false, автоматический серверный этап пропускается.

Для отключения задайте ту же variable в `false`. Ручные деплой и rollback останутся.
Concurrency сериализует обновления; устаревший ожидающий выпуск пропускается.
Новый push во время уже начатого обновления обрабатывается следующим успешным циклом.
