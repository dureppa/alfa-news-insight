"""Explicit paid gateway check or bounded analysis of a prepared local context."""

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from openai import AuthenticationError
from pydantic import SecretStr, TypeAdapter, ValidationError

from agent.bank_rag import configured_bank_tools
from agent.bank_rag.models import SearchUnavailableError
from agent.contracts import AgentContext, AudienceRole
from agent.debug import DebugLoggingError, configure_console_logging
from agent.gateway import LangChainGatewayModel
from agent.local_run import analyze_prepared
from agent.ports import ModelBudgetExceededError, ModelOutputError
from agent.recommendations import recommendation_service, select_recommended_context
from agent.settings import GatewaySettings
from agent.storage import PostgresRunRepository, RunStorageError
from agent.usage import UsagePersistenceError


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка API агента Альфа-Хака")
    parser.add_argument(
        "command",
        choices=("check-api", "analyze", "analyze-recommended", "init-db"),
        help="Проверка API, анализ подготовленного JSON или инициализация БД",
    )
    parser.add_argument(
        "--env-file", type=Path, help="Локальный файл настроек; окружение имеет приоритет"
    )
    parser.add_argument("--context-file", type=Path, help="JSON по схеме AgentContext для analyze")
    parser.add_argument("--company-id", help="Разрешённая компания для analyze-recommended")
    parser.add_argument("--role", choices=("management", "finance", "risk"))
    parser.add_argument(
        "--as-of", type=datetime.fromisoformat, help="Момент отбора с часовым поясом"
    )
    parser.add_argument("--output-dir", type=Path, default=Path("agent/data/runs"))
    parser.add_argument(
        "--debug-llm",
        action="store_true",
        help="Сохранять тексты запросов/ответов локально (содержат данные контекста)",
    )
    parser.add_argument(
        "--store-db",
        action="store_true",
        help="Сохранить analyze в PostgreSQL (ALFA_AGENT_DATABASE_URL)",
    )
    arguments = parser.parse_args(argv)
    if arguments.store_db and arguments.command not in {"analyze", "analyze-recommended"}:
        parser.error("--store-db используется только с analyze или analyze-recommended")
    if arguments.command == "analyze-recommended":
        if not arguments.company_id:
            parser.error("analyze-recommended требует --company-id")
    elif any(
        value is not None for value in (arguments.company_id, arguments.role, arguments.as_of)
    ):
        parser.error("--company-id, --role и --as-of используются только с analyze-recommended")
    context: AgentContext | None = None
    if arguments.command == "analyze":
        if arguments.context_file is None:
            parser.error("analyze требует --context-file")
        try:
            context = AgentContext.model_validate_json(
                arguments.context_file.read_text(encoding="utf-8")
            )
        except (OSError, UnicodeError):
            print("Не удалось прочитать файл контекста.", file=sys.stderr)
            return 2
        except ValidationError:
            print(
                "Контекст не соответствует схеме AgentContext. Запрос к LLM не выполнен.",
                file=sys.stderr,
            )
            return 2
    elif arguments.context_file is not None:
        parser.error("--context-file используется только с analyze")
    values: dict[str, str] = {}
    if arguments.env_file is not None:
        if not arguments.env_file.is_file():
            print("Файл настроек не найден.", file=sys.stderr)
            return 2
        try:
            values.update(
                {
                    key: value
                    for key, value in dotenv_values(arguments.env_file).items()
                    if value is not None
                }
            )
        except (OSError, UnicodeError):
            print("Не удалось прочитать файл настроек.", file=sys.stderr)
            return 2
    values.update(os.environ)
    if arguments.debug_llm:
        values["ALFA_LLM_DEBUG"] = "true"
    repository: PostgresRunRepository | None = None
    if arguments.store_db or arguments.command == "init-db":
        dsn = values.get("ALFA_AGENT_DATABASE_URL", "")
        if not dsn.strip():
            print("Задайте ALFA_AGENT_DATABASE_URL. Запрос к LLM не выполнен.", file=sys.stderr)
            return 2
        repository = PostgresRunRepository(SecretStr(dsn))
    if arguments.command == "init-db":
        assert repository is not None
        try:
            asyncio.run(repository.initialize())
        except RunStorageError:
            print("Не удалось создать схему агента: проверьте PostgreSQL и права.", file=sys.stderr)
            return 1
        print("Схема agent_analysis готова. LLM не вызывалась.")
        return 0
    if arguments.command == "analyze-recommended":
        try:
            role = TypeAdapter[AudienceRole | None](AudienceRole | None).validate_python(
                arguments.role
            )
            context = asyncio.run(
                select_recommended_context(
                    recommendation_service(values),
                    arguments.company_id,
                    role,
                    as_of=arguments.as_of,
                )
            )
        except (ValueError, KeyError, RuntimeError, psycopg.Error):
            print(
                "Не удалось получить ML-контекст: проверьте RECOMMENDATIONS_DATABASE_URL, импорт данных, компанию и дату отбора. LLM не вызывалась.",
                file=sys.stderr,
            )
            return 2
        if context is None:
            print("Подходящих событий нет. LLM не вызывалась; запуск анализа не создан.")
            return 0
        print(
            "Выбрано ML: компания="
            + context.company.company_id
            + " событие="
            + context.event.event_id
            + " роль="
            + (context.audience_role or "не задана")
        )
    try:
        settings = GatewaySettings.from_env(values)
    except ValidationError as error:
        fields = sorted({str(item["loc"][0]) for item in error.errors(include_input=False)})
        print("Проверьте настройки LLM: " + ", ".join(fields), file=sys.stderr)
        return 2
    configure_console_logging()
    try:
        if context is not None:
            bank_tools = configured_bank_tools(values)
            if bank_tools is not None:
                asyncio.run(bank_tools.check_ready())
            path, saved = asyncio.run(
                analyze_prepared(
                    settings,
                    context,
                    arguments.output_dir,
                    repository=repository,
                    bank_tools=bank_tools,
                )
            )
            print("Результат: " + str(path))
            print("Статус: " + saved.result.status)
            if repository is not None:
                print("PostgreSQL: запуск сохранён, run_id=" + str(saved.run_id))
            print("Вызовы модели: " + str(saved.result.model_calls))
            print("Журнал токенов: " + saved.usage_file)
            if saved.debug_file is not None:
                print("Диагностика LLM: " + saved.debug_file)
            if saved.result.error is not None:
                print(
                    "Ошибка: " + saved.result.error.code + " на этапе " + saved.result.error.stage
                )
                return 1
        else:
            asyncio.run(_check(settings))
    except SearchUnavailableError:
        print(
            "Банковский поиск недоступен: проверьте корпус и индекс. Повторного LLM-запроса нет.",
            file=sys.stderr,
        )
        return 1
    except RunStorageError as error:
        print(
            "Ошибка хранения запуска: проверьте PostgreSQL и init-db. Повторного LLM-запроса нет.",
            file=sys.stderr,
        )
        if error.result_file is not None:
            print("Локальный результат: " + str(error.result_file), file=sys.stderr)
        return 1
    except AuthenticationError:
        print(
            "Сервис моделей отклонил доступ (HTTP 401). Проверьте настройки шлюза и его подключение к провайдеру.",
            file=sys.stderr,
        )
        return 1
    except DebugLoggingError:
        print(
            "Не удалось сохранить диагностический журнал LLM. Повторного запроса нет.",
            file=sys.stderr,
        )
        return 1
    except UsagePersistenceError:
        print(
            "Не удалось сохранить журнал токенов. Проверьте ALFA_LLM_USAGE_DIR; запроса повторно не будет.",
            file=sys.stderr,
        )
        return 1
    except ModelBudgetExceededError:
        print("Общий бюджет ключа исчерпан. Сброс по инструкции — в 03:00 МСК.", file=sys.stderr)
        return 1
    except TimeoutError:
        print("Превышено время запроса. Автоматического повтора нет.", file=sys.stderr)
        return 1
    except ModelOutputError:
        print("API ответил, но текст пуст, отклонён или обрезан лимитом.", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, asyncio.CancelledError):
        return 130
    except Exception:
        print(
            "Выполнение не удалось. Проверьте доступ к шлюзу, ключ и каталог результатов.",
            file=sys.stderr,
        )
        return 1
    return 0


async def _check(settings: GatewaySettings) -> None:
    async with LangChainGatewayModel(settings) as model:
        print("Журнал токенов: " + str(model.usage_journal.path))
        if model.debug_journal is not None:
            print("Диагностика LLM: " + str(model.debug_journal.path))
        async with asyncio.timeout(settings.timeout_seconds):
            usage = await model.check_api()
    print("API доступен. Модель: " + settings.model)
    print(
        "Токены: " + (str(usage.total_tokens) if usage.total_tokens is not None else "не сообщены")
    )


if __name__ == "__main__":
    raise SystemExit(main())
