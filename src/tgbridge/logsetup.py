"""Logging that cannot leak the api_hash, the token, or the phone number."""

from __future__ import annotations

import logging

from .config import Settings
from .redact import RedactingFilter, SecretRedactor


def build_redactor(settings: Settings) -> SecretRedactor:
    redactor = SecretRedactor([settings.api_hash, settings.token, settings.phone])
    return redactor


def setup_logging(level: str = "info", settings: Settings | None = None) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
    if settings is not None:
        handler.addFilter(RedactingFilter(build_redactor(settings)))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    # uvicorn installs its own handlers; route them through ours so redaction applies.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
