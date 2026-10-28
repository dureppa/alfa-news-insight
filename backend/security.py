"""Application-level request limits and browser security headers."""

from __future__ import annotations

import ipaddress
import os
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from ipaddress import IPv4Network, IPv6Network
from time import monotonic
from urllib.parse import urlsplit

from fastapi import FastAPI
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

Network = IPv4Network | IPv6Network


def _int_env(values: Mapping[str, str], name: str, default: int, minimum: int) -> int:
    raw = values.get(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an integer") from error
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _networks(raw: str) -> tuple[Network, ...]:
    result: list[Network] = []
    for item in raw.split(","):
        value = item.strip()
        if not value:
            continue
        try:
            result.append(ipaddress.ip_network(value, strict=False))
        except ValueError as error:
            raise ValueError(f"Invalid proxy network: {value}") from error
    return tuple(result)


@dataclass(frozen=True, slots=True)
class SecuritySettings:
    rate_limit_enabled: bool = True
    max_body_bytes: int = 1_048_576
    rate_limit_per_minute: int = 240
    rate_limit_burst: int = 60
    expensive_rate_limit_per_minute: int = 12
    expensive_rate_limit_burst: int = 4
    write_rate_limit_per_minute: int = 60
    write_rate_limit_burst: int = 15
    trusted_proxy_networks: tuple[Network, ...] = ()
    allowed_hosts: tuple[str, ...] = ("*",)
    hsts: bool = False

    @classmethod
    def from_env(cls, values: Mapping[str, str] | None = None) -> SecuritySettings:
        values = os.environ if values is None else values
        hosts = tuple(
            host.strip().lower()
            for host in values.get("APP_ALLOWED_HOSTS", "*").split(",")
            if host.strip()
        )
        if not hosts:
            hosts = ("*",)
        return cls(
            rate_limit_enabled=values.get("APP_RATE_LIMIT_ENABLED", "true").strip().lower()
            in {"1", "true", "yes", "on"},
            max_body_bytes=_int_env(values, "APP_SECURITY_MAX_BODY_BYTES", 1_048_576, 1),
            rate_limit_per_minute=_int_env(values, "APP_RATE_LIMIT_PER_MINUTE", 240, 1),
            rate_limit_burst=_int_env(values, "APP_RATE_LIMIT_BURST", 60, 1),
            expensive_rate_limit_per_minute=_int_env(
                values, "APP_EXPENSIVE_RATE_LIMIT_PER_MINUTE", 12, 1
            ),
            expensive_rate_limit_burst=_int_env(values, "APP_EXPENSIVE_RATE_LIMIT_BURST", 4, 1),
            write_rate_limit_per_minute=_int_env(values, "APP_WRITE_RATE_LIMIT_PER_MINUTE", 60, 1),
            write_rate_limit_burst=_int_env(values, "APP_WRITE_RATE_LIMIT_BURST", 15, 1),
            trusted_proxy_networks=_networks(
                values.get("APP_TRUSTED_PROXY_NETWORKS", "127.0.0.1/32,::1/128")
            ),
            allowed_hosts=hosts,
            hsts=values.get("APP_SECURITY_HSTS", "false").strip().lower()
            in {"1", "true", "yes", "on"},
        )


@dataclass(slots=True)
class _Bucket:
    tokens: float
    updated_at: float


class _TokenBucketLimiter:
    def __init__(self, max_buckets: int = 10_000) -> None:
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()
        self._max_buckets = max_buckets

    def allow(self, key: str, per_minute: int, burst: int) -> tuple[bool, int]:
        now = monotonic()
        refill = per_minute / 60
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                if len(self._buckets) >= self._max_buckets:
                    oldest = min(self._buckets, key=lambda item: self._buckets[item].updated_at)
                    del self._buckets[oldest]
                bucket = _Bucket(tokens=float(burst), updated_at=now)
                self._buckets[key] = bucket
            else:
                bucket.tokens = min(
                    float(burst), bucket.tokens + (now - bucket.updated_at) * refill
                )
                bucket.updated_at = now
            if bucket.tokens < 1:
                return False, 0
            bucket.tokens -= 1
            return True, max(0, int(bucket.tokens))


class _RequestTooLargeError(Exception):
    pass


def _host_matches(host: str, allowed: tuple[str, ...]) -> bool:
    if "*" in allowed:
        return True
    for pattern in allowed:
        if pattern.startswith("*.") and host.endswith(pattern[1:]):
            return True
        if host == pattern:
            return True
    return False


def _request_host(headers: Headers) -> str:
    raw = headers.get("host", "")
    return (urlsplit(f"//{raw}").hostname or "").lower().rstrip(".")


def _peer_ip(scope: Scope) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    client = scope.get("client")
    if not isinstance(client, tuple) or not client or not isinstance(client[0], str):
        return None
    try:
        return ipaddress.ip_address(client[0])
    except ValueError:
        return None


def _client_key(scope: Scope, headers: Headers, settings: SecuritySettings) -> str:
    peer = _peer_ip(scope)
    if peer is not None and any(peer in network for network in settings.trusted_proxy_networks):
        forwarded = headers.get("x-forwarded-for", "")
        if forwarded:
            # Nginx appends the address it observed. Taking the right-most
            # value prevents a client-supplied leading XFF value from evading limits.
            candidate = forwarded.rsplit(",", 1)[-1].strip()
            try:
                return str(ipaddress.ip_address(candidate))
            except ValueError:
                pass
    return str(peer or "unknown")


def _rate_class(path: str, method: str) -> tuple[str, int, int]:
    if path.endswith("/live") or path.endswith("/explain") or "/chat/messages" in path:
        return "expensive", 12, 4
    if method in {"POST", "PUT", "PATCH", "DELETE"}:
        return "write", 60, 15
    return "general", 240, 60


def _base_response_headers(settings: SecuritySettings) -> dict[str, str]:
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        "Content-Security-Policy": (
            "default-src 'self'; base-uri 'self'; frame-ancestors 'none'; object-src 'none'; "
            "img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; form-action 'self'"
        ),
    }
    if settings.hsts:
        headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return headers


class SecurityMiddleware:
    """Reject abusive HTTP requests before they reach route handlers."""

    def __init__(self, app: ASGIApp, settings: SecuritySettings | None = None) -> None:
        self.app = app
        self.settings = settings or SecuritySettings.from_env()
        self.limiter = _TokenBucketLimiter()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        host = _request_host(headers)
        if not _host_matches(host, self.settings.allowed_hosts):
            response = JSONResponse(
                {"error": "Недопустимый адрес запроса."},
                status_code=400,
                headers=_base_response_headers(self.settings),
            )
            await response(scope, receive, send)
            return
        method = str(scope.get("method", "GET"))
        path = str(scope.get("path", "/"))
        content_length = headers.get("content-length")
        if content_length is not None:
            try:
                too_large = int(content_length) > self.settings.max_body_bytes
            except ValueError:
                too_large = True
            if too_large:
                response = JSONResponse(
                    {"error": "Слишком большой запрос."},
                    status_code=413,
                    headers=_base_response_headers(self.settings),
                )
                await response(scope, receive, send)
                return
        category, default_rate, default_burst = _rate_class(path, method)
        if category == "expensive":
            per_minute = self.settings.expensive_rate_limit_per_minute
            burst = self.settings.expensive_rate_limit_burst
        elif category == "write":
            per_minute = self.settings.write_rate_limit_per_minute
            burst = self.settings.write_rate_limit_burst
        else:
            per_minute = self.settings.rate_limit_per_minute
            burst = self.settings.rate_limit_burst
        if (per_minute, burst) == (0, 0):
            per_minute, burst = default_rate, default_burst
        if self.settings.rate_limit_enabled:
            allowed, remaining = self.limiter.allow(
                f"{_client_key(scope, headers, self.settings)}:{category}", per_minute, burst
            )
        else:
            allowed, remaining = True, burst
        if not allowed:
            response = JSONResponse(
                {"error": "Слишком много запросов. Повторите позже."},
                status_code=429,
                headers={
                    **_base_response_headers(self.settings),
                    "Retry-After": "5",
                    "X-RateLimit-Limit": str(per_minute),
                },
            )
            await response(scope, receive, send)
            return

        received_bytes = 0

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message.get("type") == "http.request":
                body = message.get("body", b"")
                if isinstance(body, bytes):
                    received_bytes += len(body)
                    if received_bytes > self.settings.max_body_bytes:
                        raise _RequestTooLargeError
            return message

        async def send_with_headers(message: Message) -> None:
            if message.get("type") == "http.response.start":
                response_headers = MutableHeaders(scope=message)
                for name, value in _base_response_headers(self.settings).items():
                    response_headers.append(name, value)
                response_headers.append("X-RateLimit-Limit", str(per_minute))
                response_headers.append("X-RateLimit-Remaining", str(remaining))
            await send(message)

        try:
            await self.app(scope, limited_receive, send_with_headers)
        except _RequestTooLargeError:
            response = JSONResponse(
                {"error": "Слишком большой запрос."},
                status_code=413,
                headers=_base_response_headers(self.settings),
            )
            await response(scope, receive, send)


def install_security(app: FastAPI, settings: SecuritySettings | None = None) -> None:
    app.add_middleware(SecurityMiddleware, settings=settings)
