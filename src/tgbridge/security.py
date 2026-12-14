"""Safety by default: loopback-only, same-origin, JSON-only, optional token.

This runs as raw ASGI middleware so it can refuse a request before FastAPI
parses a body, and so it never buffers a streaming response.
"""

from __future__ import annotations

import json
import secrets
from collections.abc import Awaitable, Callable

from .config import Settings

MAX_BODY_BYTES = 256 * 1024
PUBLIC_PATHS = frozenset({"/healthz", "/api/status"})
PROTECTED_PREFIXES = ("/v1/", "/api/")

SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
)


def host_without_port(host_header: str) -> str:
    """``127.0.0.1:8788`` -> ``127.0.0.1``; ``[::1]:8788`` -> ``::1``."""
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        end = host.find("]")
        return host[1:end] if end > 0 else host
    if host.count(":") == 1:
        return host.split(":", 1)[0]
    return host


def bearer_token(headers: dict[str, str]) -> str:
    raw = headers.get("authorization", "")
    scheme, _, value = raw.partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


class SecurityMiddleware:
    """Order matters: Host, then content type, then the token."""

    def __init__(self, app: Callable, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {key.decode("latin-1").lower(): value.decode("latin-1") for key, value in scope.get("headers", [])}
        path = scope.get("path", "/")
        method = scope.get("method", "GET").upper()

        if not self._host_allowed(headers.get("host", "")):
            await _send_json(
                send,
                403,
                {"error": {"message": "Host header is not allowed.", "type": "invalid_request_error", "code": "bad_host"}},
            )
            return

        if method in ("POST", "PUT", "PATCH"):
            content_type = headers.get("content-type", "").split(";", 1)[0].strip().lower()
            if content_type != "application/json":
                await _send_json(
                    send,
                    415,
                    {
                        "error": {
                            "message": "Send application/json. Form posts are refused on purpose.",
                            "type": "invalid_request_error",
                            "code": "unsupported_media_type",
                        }
                    },
                )
                return
            try:
                length = int(headers.get("content-length", "0") or 0)
            except ValueError:
                length = 0
            if length > MAX_BODY_BYTES:
                await _send_json(
                    send,
                    413,
                    {"error": {"message": "Request body is too large.", "type": "invalid_request_error", "code": "body_too_large"}},
                )
                return

        if self._needs_token(path) and not self._token_ok(headers):
            await _send_json(
                send,
                401,
                {"error": {"message": "Missing or wrong bearer token.", "type": "invalid_request_error", "code": "unauthorized"}},
                extra_headers=[(b"www-authenticate", b'Bearer realm="telegram-openai-bridge"')],
            )
            return

        await self.app(scope, receive, self._with_security_headers(send))

    # -- helpers --------------------------------------------------------
    def _host_allowed(self, host_header: str) -> bool:
        host = host_without_port(host_header)
        if not host:
            return False
        return host in self.settings.allowed_hosts

    def _needs_token(self, path: str) -> bool:
        if not self.settings.token:
            return False
        if path in PUBLIC_PATHS:
            return False
        return path.startswith(PROTECTED_PREFIXES)

    def _token_ok(self, headers: dict[str, str]) -> bool:
        provided = bearer_token(headers)
        if not provided:
            return False
        return secrets.compare_digest(provided, self.settings.token)

    @staticmethod
    def _with_security_headers(send) -> Callable:
        async def wrapped(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(SECURITY_HEADERS)
                message = {**message, "headers": headers}
            await send(message)

        return wrapped


async def _send_json(send, status: int, payload: dict, *, extra_headers: list[tuple[bytes, bytes]] | None = None) -> None:
    body = json.dumps(payload).encode("utf-8")
    headers = [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode()),
        *SECURITY_HEADERS,
        *(extra_headers or []),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})
