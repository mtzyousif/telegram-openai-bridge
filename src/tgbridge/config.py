"""Configuration: one .env file, read once, validated before the server starts."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path

from .redact import mask_phone, mask_secret

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0".replace("0.0.0.0", "::1")})
PROMPT_MODES = ("last", "transcript")
DEFAULT_PORT = 8788
MIN_TOKEN_LENGTH = 16


class ConfigError(ValueError):
    """Something in the environment would make the gateway unsafe or broken."""


def is_loopback(host: str) -> bool:
    host = host.strip().strip("[]").lower()
    return host in {"127.0.0.1", "localhost", "::1"} or host.startswith("127.")


def parse_env_file(text: str) -> dict[str, str]:
    """Parse the small subset of .env syntax we actually use.

    Supports ``KEY=value``, blank lines, ``#`` comments, an optional ``export``
    prefix, single or double quoted values (double quotes understand ``\\n`` and
    ``\\t``), and trailing comments on unquoted values.
    """
    values: dict[str, str] = {}
    for raw_line in text.lstrip("\ufeff").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            quote = value[0]
            value = value[1:-1]
            if quote == '"':
                value = value.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"')
        else:
            # Strip a trailing comment only when it follows whitespace, so a
            # value such as "abc#def" survives.
            for marker in (" #", "\t#"):
                if marker in value:
                    value = value.split(marker, 1)[0].rstrip()
        values[key] = value
    return values


def read_env(env_file: Path | None = None) -> dict[str, str]:
    """Real environment first, then the .env file (environment wins)."""
    merged: dict[str, str] = {}
    if env_file and env_file.is_file():
        merged.update(parse_env_file(env_file.read_text(encoding="utf-8")))
    merged.update({k: v for k, v in os.environ.items() if k.startswith(("TG_", "HOST", "PORT", "ALLOWED_", "PROMPT_", "QUIET_", "FIRST_", "TOTAL_", "LOG_", "SESSION_", "DATA_"))})
    return merged


def _get(env: Mapping[str, str], *names: str, default: str = "") -> str:
    for name in names:
        value = env.get(name)
        if value is not None and value.strip() != "":
            return value.strip()
    return default


def _as_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = _get(env, name, default=str(default))
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from exc


def _as_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = _get(env, name, default=str(default))
    try:
        return int(float(raw))
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from exc


@dataclass(frozen=True)
class Settings:
    """Everything the app needs, with secrets marked so they stay out of logs."""

    api_id: int = 0
    api_hash: str = ""
    phone: str = ""
    bot_username: str = "instinct_telegram_bot"
    session_path: Path = Path("data/session")
    host: str = "127.0.0.1"
    port: int = DEFAULT_PORT
    token: str = ""
    prompt_mode: str = "last"
    model_name: str = "telegram-bot"
    quiet_gap: float = 2.0
    first_reply_timeout: float = 90.0
    total_timeout: float = 240.0
    queue_timeout: float = 30.0
    log_level: str = "info"
    demo: bool = False
    extra_hosts: tuple[str, ...] = field(default_factory=tuple)

    # -- construction ---------------------------------------------------
    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None, *, env_file: Path | None = None) -> "Settings":
        env = dict(env or read_env(env_file))
        extra = tuple(
            part.strip().lower()
            for part in _get(env, "ALLOWED_HOSTS", "TG_ALLOWED_HOSTS").split(",")
            if part.strip()
        )
        return cls(
            api_id=_as_int(env, "TG_API_ID", 0),
            api_hash=_get(env, "TG_API_HASH"),
            phone=_get(env, "TG_PHONE"),
            bot_username=_get(env, "TG_BOT", default="instinct_telegram_bot").lstrip("@"),
            session_path=Path(_get(env, "SESSION_PATH", default="data/session")),
            host=_get(env, "HOST", default="127.0.0.1"),
            port=_as_int(env, "PORT", DEFAULT_PORT),
            token=_get(env, "TG_TOKEN"),
            prompt_mode=_get(env, "PROMPT_MODE", default="last").lower(),
            model_name=_get(env, "MODEL_NAME", default="telegram-bot"),
            quiet_gap=_as_float(env, "QUIET_GAP", 2.0),
            first_reply_timeout=_as_float(env, "FIRST_REPLY_TIMEOUT", 90.0),
            total_timeout=_as_float(env, "TOTAL_TIMEOUT", 240.0),
            queue_timeout=_as_float(env, "QUEUE_TIMEOUT", 30.0),
            log_level=_get(env, "LOG_LEVEL", default="info").lower(),
            demo=_get(env, "TG_DEMO", default="0") in {"1", "true", "yes", "on"},
            extra_hosts=extra,
        )

    # -- checks ---------------------------------------------------------
    def validate(self) -> "Settings":
        """Refuse to start in an unsafe or obviously broken configuration."""
        if self.prompt_mode not in PROMPT_MODES:
            raise ConfigError(f"PROMPT_MODE must be one of {PROMPT_MODES}, got {self.prompt_mode!r}")
        if not 0 < self.port < 65536:
            raise ConfigError(f"PORT must be between 1 and 65535, got {self.port}")
        if self.quiet_gap <= 0:
            raise ConfigError("QUIET_GAP must be greater than zero")
        if self.first_reply_timeout <= 0 or self.total_timeout <= 0:
            raise ConfigError("FIRST_REPLY_TIMEOUT and TOTAL_TIMEOUT must be greater than zero")
        if self.first_reply_timeout > self.total_timeout:
            raise ConfigError("FIRST_REPLY_TIMEOUT cannot be larger than TOTAL_TIMEOUT")
        if not self.demo:
            if self.api_id <= 0:
                raise ConfigError("TG_API_ID is missing. Run `python -m tgbridge setup` first.")
            if len(self.api_hash) < 16:
                raise ConfigError("TG_API_HASH looks too short. Get it from https://my.telegram.org")
        if not is_loopback(self.host):
            if not self.token:
                raise ConfigError(
                    "HOST is not loopback, so the API would be reachable from your network. "
                    "Set TG_TOKEN to a long random string first (see README: running it on your phone)."
                )
            if len(self.token) < MIN_TOKEN_LENGTH:
                raise ConfigError(f"TG_TOKEN must be at least {MIN_TOKEN_LENGTH} characters when HOST is not loopback.")
        return self

    def replace(self, **changes: object) -> "Settings":
        return replace(self, **changes)  # type: ignore[arg-type]

    # -- presentation ---------------------------------------------------
    @property
    def allowed_hosts(self) -> frozenset[str]:
        """Host header values we accept, lower-cased, without ports."""
        hosts = {"127.0.0.1", "localhost", "::1", "[::1]", self.host.lower()}
        hosts.update(self.extra_hosts)
        return frozenset(h for h in hosts if h)

    def public_summary(self) -> dict[str, object]:
        """Safe to log or return from /api/status: no secrets, no phone digits."""
        return {
            "bot": self.bot_username,
            "model": self.model_name,
            "host": self.host,
            "port": self.port,
            "auth_required": bool(self.token),
            "prompt_mode": self.prompt_mode,
            "demo": self.demo,
            "session_file": str(self.session_path),
            "phone": mask_phone(self.phone),
            "api_id": self.api_id,
            "api_hash": mask_secret(self.api_hash),
        }

    def __repr__(self) -> str:  # never print secrets, even in a traceback
        fields = ", ".join(f"{key}={value!r}" for key, value in self.public_summary().items())
        return f"Settings({fields})"
