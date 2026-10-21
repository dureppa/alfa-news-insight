"""Explicit single-request connectivity check; importing the agent is offline."""

import argparse
import asyncio
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from dotenv import dotenv_values
from openai import AuthenticationError
from pydantic import ValidationError

from agent.gateway import LangChainGatewayModel
from agent.ports import ModelBudgetExceededError, ModelOutputError
from agent.settings import GatewaySettings
from agent.usage import UsagePersistenceError


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Проверка API агента Альфа-Хака")
    parser.add_argument(
        "command", choices=("check-api",), help="Один платный запрос без данных клиента"
    )
    parser.add_argument(
        "--env-file", type=Path, help="Локальный файл настроек; окружение имеет приоритет"
    )
    arguments = parser.parse_args(argv)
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
    try:
        settings = GatewaySettings.from_env(values)
    except ValidationError as error:
        fields = sorted({str(item["loc"][0]) for item in error.errors(include_input=False)})
        print("Проверьте настройки LLM: " + ", ".join(fields), file=sys.stderr)
        return 2
    try:
        asyncio.run(_check(settings))
    except AuthenticationError:
        print(
            "Шлюз отклонил ключ (HTTP 401). Проверьте ключ команды в .env и его активацию у организаторов.",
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
        print("Проверка API не удалась. Проверьте доступ к шлюзу и ключ команды.", file=sys.stderr)
        return 1
    return 0


async def _check(settings: GatewaySettings) -> None:
    async with LangChainGatewayModel(settings) as model:
        print("Журнал токенов: " + str(model.usage_journal.path))
        async with asyncio.timeout(settings.timeout_seconds):
            usage = await model.check_api()
    print("API доступен. Модель: " + settings.model)
    print(
        "Токены: " + (str(usage.total_tokens) if usage.total_tokens is not None else "не сообщены")
    )


if __name__ == "__main__":
    raise SystemExit(main())
