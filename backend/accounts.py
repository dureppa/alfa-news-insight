"""Демонстрационные аккаунты в памяти процесса.

После перезапуска сервера регистрации пропадают. База здесь не используется.
"""

import hashlib
import hmac
import secrets

from pydantic import BaseModel, ConfigDict

from backend.models import User
from backend.stubs import DIRECTIONS, TEAMS, find_option


class _StoredUser(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    user: User
    password_hash: str


_users_by_email: dict[str, _StoredUser] = {}
_users_by_id: dict[str, _StoredUser] = {}


def _hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${digest.hex()}"


def _check_password(password: str, stored: str) -> bool:
    salt, _, _digest = stored.partition("$")
    if not salt:
        return False
    return hmac.compare_digest(_hash_password(password, salt), stored)


def register(
    name: str, email: str, password: str, team_id: str, direction_id: str
) -> tuple[User | None, str | None]:
    clean_name = name.strip()
    clean_email = email.strip().lower()
    team = find_option(TEAMS, team_id)
    direction = find_option(DIRECTIONS, direction_id)
    if not clean_name or not clean_email or not password:
        return None, "Заполните имя, почту и пароль."
    if len(password) < 6:
        return None, "Пароль должен быть не короче 6 символов."
    if team is None or direction is None:
        return None, "Выберите команду и направление из списка."
    if clean_email in _users_by_email:
        return None, "Аккаунт с такой почтой уже есть. Войдите."
    user = User(
        id=secrets.token_hex(8),
        name=clean_name,
        email=clean_email,
        team_id=team.id,
        team_name=team.name,
        direction_id=direction.id,
        direction_name=direction.name,
    )
    stored = _StoredUser(user=user, password_hash=_hash_password(password))
    _users_by_email[clean_email] = stored
    _users_by_id[user.id] = stored
    return user, None


def authenticate(email: str, password: str) -> tuple[User | None, str | None]:
    stored = _users_by_email.get(email.strip().lower())
    if stored is None or not _check_password(password, stored.password_hash):
        return None, "Неверная почта или пароль."
    return stored.user, None


def clear_users() -> None:
    _users_by_email.clear()
    _users_by_id.clear()


def get_user(user_id: str) -> User | None:
    stored = _users_by_id.get(user_id)
    if stored is None:
        return None
    return stored.user


def update_profile(user_id: str, team_id: str, direction_id: str) -> tuple[User | None, str | None]:
    stored = _users_by_id.get(user_id)
    if stored is None:
        return None, "Нужно войти."
    team = find_option(TEAMS, team_id)
    direction = find_option(DIRECTIONS, direction_id)
    if team is None or direction is None:
        return None, "Выберите команду и направление из списка."
    current = stored.user
    user = User(
        id=current.id,
        name=current.name,
        email=current.email,
        team_id=team.id,
        team_name=team.name,
        direction_id=direction.id,
        direction_name=direction.name,
    )
    updated = _StoredUser(user=user, password_hash=stored.password_hash)
    _users_by_email[user.email] = updated
    _users_by_id[user.id] = updated
    return user, None
