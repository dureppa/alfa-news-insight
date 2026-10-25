"""Session signing settings for local development and a shared deployment."""

import os
from collections.abc import Mapping

from fastapi import FastAPI
from pydantic import SecretStr
from starlette.middleware.sessions import SessionMiddleware

from backend.models import ApiModel

DEVELOPMENT_SECRET = "dev-only-alfa-news-insight"


class SessionSettings(ApiModel):
    secret_key: SecretStr
    https_only: bool = False

    @classmethod
    def from_env(cls, values: Mapping[str, str] | None = None) -> "SessionSettings":
        values = os.environ if values is None else values
        secret = values.get("APP_SESSION_SECRET", "").strip()
        if secret and len(secret) < 32:
            raise ValueError("APP_SESSION_SECRET must contain at least 32 characters")
        return cls.model_validate(
            {
                "secret_key": secret or DEVELOPMENT_SECRET,
                "https_only": values.get("APP_SESSION_HTTPS_ONLY", "false"),
            }
        )


def install_sessions(app: FastAPI, settings: SessionSettings | None = None) -> None:
    settings = settings or SessionSettings.from_env()
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key.get_secret_value(),
        same_site="lax",
        https_only=settings.https_only,
    )
