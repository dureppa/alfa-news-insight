# Настройки GitHub

Защита `main` включена 27 октября 2026 года. Её декларация —
`ops/main-protection.json`. Требуются PR, актуальная относительно main ветка,
успешный `repository-check` от GitHub Actions (app ID 15368) и закрытые обсуждения.
Force-push, удаление ветки и обход ограничений администратором запрещены.

Количество обязательных одобрений — 0: пользователь явно разрешил агенту создавать
и сливать проверенные PR без дополнительных подтверждений в этой задаче.
CODEOWNERS определяет адресатов ревью, но сам по себе не делает одобрение обязательным.
Изменение этой политики требует отдельного согласованного решения команды.

Настройки можно прочитать через `gh api repos/dureppa/alfa-news-insight/branches/main/protection`.
Для применения декларации с правами администратора сначала сравните её с текущими
настройками, сохранив новые ограничения команды, затем используйте:

```bash
gh api repos/dureppa/alfa-news-insight/branches/main/protection \
  -X PUT --input ops/main-protection.json
```

Проверки PR имеют только `contents: read`. Публикация дополнительно получает
`actions: read` и `packages: write` только для release job. CD имеет чтение Actions
и использует environment `demo`; его серверные секреты настраиваются вне Git.
Доступность environments и дополнительных правил одобрения зависит от тарифа.

Environment `demo` создан с `deployment_branch_policy.protected_branches=true`:
допускаются только защищённые ветки. Для целевого сервера заданы `DEPLOY_HOST`,
`DEPLOY_USER`, `DEPLOY_KNOWN_HOSTS` и `DEPLOY_PATH`; приватный `DEPLOY_SSH_KEY`
добавляется владельцем. Repository variable `AUTO_DEPLOY_ENABLED=true` включает
автоматический серверный этап после успешного CI и выпуска.
Правила required reviewers для environments недоступны на текущем тарифе приватного
репозитория; обязательная защита main и CI при этом включены.
