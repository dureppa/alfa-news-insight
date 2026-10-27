"""Prepare development tools and isolated SQL checks without reading application secrets."""

import argparse
import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATABASES = {
    "APP_TEST_DATABASE_URL": "app_test",
    "RECOMMENDATIONS_TEST_DATABASE_URL": "recommendations_test",
    "AGENT_TEST_DATABASE_URL": "agent_test",
    "BANK_RAG_TEST_DATABASE_URL": "bank_test",
    "PDF_TEST_DATABASE_URL": "pdf_test",
}


def run(
    command: Sequence[str], *, capture: bool = False, env: Mapping[str, str] | None = None
) -> str:
    result = subprocess.run(
        command, cwd=ROOT, check=True, text=True, capture_output=capture, env=env
    )
    return result.stdout.strip() if capture else ""


def require_tool(name: str) -> None:
    if shutil.which(name) is None:
        raise RuntimeError(f"Не найдена команда {name}. См. docs/development/README.md.")


def doctor() -> None:
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Для проекта нужен Python 3.12; закреплённая версия — .python-version.")
    for name in ("node", "npm", "just", "uv", "docker"):
        require_tool(name)
    version = run(["node", "--version"], capture=True)
    match = re.fullmatch(r"v(\d+)\..*", version)
    if match is None or int(match[1]) < 22:
        raise RuntimeError("Нужен Node.js 22 или новее; CI и Docker используют Node.js 22.")
    run(["docker", "compose", "version"], capture=True)
    run(["docker", "info", "--format", "{{.ServerVersion}}"], capture=True)
    if (
        not (ROOT / ".venv/bin/python").exists()
        or not (ROOT / "frontend/node_modules/.package-lock.json").exists()
    ):
        raise RuntimeError("Не установлены зависимости. Выполните just setup.")
    print(f"Окружение готово: Python {sys.version.split()[0]}, Node {version}, Docker Compose.")


def setup() -> None:
    for name in ("npm", "uv"):
        require_tool(name)
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("Запустите setup через Python 3.12.")
    python = ROOT / ".venv/bin/python"
    if not python.exists():
        run([sys.executable, "-m", "venv", ".venv"])
    run([str(python), "-m", "pip", "install", "-r", "backend/requirements.lock"])
    run(["npm", "--prefix", "frontend", "ci"])
    run(["npm", "--prefix", "frontend", "exec", "--", "playwright", "install", "chromium"])
    run(["uv", "sync", "--frozen", "--project", "pdf_ingestion"])
    print("Зависимости установлены. Диагностика: just doctor; проверки: just project-check.")


def compose_command() -> list[str]:
    # The checkout path isolates concurrent tasks; no application's .env is loaded.
    suffix = hashlib.sha256(str(ROOT).encode()).hexdigest()[:12]
    return [
        "docker",
        "compose",
        "--env-file",
        "/dev/null",
        "--project-name",
        f"alfa-check-{suffix}",
        "--file",
        str(ROOT / "ops/compose.test.yaml"),
    ]


def test_database_environment(container: str, port: str) -> dict[str, str]:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", container) or not port.isdecimal():
        raise RuntimeError("Некорректный адрес тестового контейнера.")
    return {
        **{
            key: f"postgresql://alfa_test:local-test-only@127.0.0.1:{port}/{database}"
            for key, database in DATABASES.items()
        },
        "BACKUP_TEST_POSTGRES_CONTAINER": container,
    }


def test_db_up() -> dict[str, str]:
    command = compose_command()
    run([*command, "up", "--detach", "--wait", "--wait-timeout", "120"])
    container = run([*command, "ps", "--quiet", "postgres"], capture=True)
    address = run([*command, "port", "postgres", "5432"], capture=True)
    if not address.startswith("127.0.0.1:"):
        raise RuntimeError("Тестовая PostgreSQL должна быть доступна только на loopback.")
    environment = test_database_environment(container, address.rsplit(":", 1)[1])
    for database in DATABASES.values():
        exists = run(
            [
                "docker",
                "exec",
                container,
                "psql",
                "-U",
                "alfa_test",
                "-d",
                "postgres",
                "-tAc",
                f"SELECT 1 FROM pg_database WHERE datname='{database}'",
            ],
            capture=True,
        )
        if exists != "1":
            run(["docker", "exec", container, "createdb", "-U", "alfa_test", database])
    target = ROOT / ".test-env"
    target.mkdir(mode=0o700, exist_ok=True)
    config = target / "database.env"
    descriptor = os.open(config, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write("".join(f"{key}={shlex.quote(value)}\n" for key, value in environment.items()))
    print("Отдельные тестовые БД готовы; подключения: .test-env/database.env.")
    return environment


def check_sql() -> None:
    environment = dict(os.environ)
    for key in ("APP_DATABASE_URL", "RECOMMENDATIONS_DATABASE_URL", "ALFA_LLM_API_KEY"):
        environment.pop(key, None)
    environment.update(test_db_up())
    environment["REQUIRE_SQL_TESTS"] = "1"
    run(["just", "project-check"], env=environment)


def dev() -> None:
    processes = [
        subprocess.Popen(
            [str(ROOT / ".venv/bin/uvicorn"), "backend.app:app", "--reload"],
            cwd=ROOT,
            start_new_session=True,
        ),
    ]
    try:
        processes.append(
            subprocess.Popen(
                ["npm", "--prefix", "frontend", "run", "dev"],
                cwd=ROOT,
                start_new_session=True,
            )
        )
        print("API: http://127.0.0.1:8000; страницы: http://127.0.0.1:5173", flush=True)
        while all(process.poll() is None for process in processes):
            time.sleep(0.25)
        raise RuntimeError("Один из процессов разработки остановился.")
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=[
            "setup",
            "doctor",
            "dev",
            "test-db-up",
            "test-db-down",
            "check-sql",
        ],
    )
    args = parser.parse_args()
    try:
        match args.command:
            case "setup":
                setup()
            case "doctor":
                doctor()
            case "dev":
                dev()
            case "test-db-up":
                test_db_up()
            case "test-db-down":
                run([*compose_command(), "down", "--volumes", "--remove-orphans"])
            case "check-sql":
                check_sql()
    except (RuntimeError, subprocess.CalledProcessError, OSError) as error:
        # Do not echo subprocess arguments or connection strings into diagnostics.
        message = str(error) if isinstance(error, RuntimeError) else type(error).__name__
        print(f"Ошибка подготовки: {message}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
