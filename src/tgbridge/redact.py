"""Keep secrets out of logs.

The gateway holds three things that must never reach a log file or a terminal:
the Telegram ``api_hash``, the API bearer token, and the phone number.  This
module has one job: scrub them from anything about to be logged.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable

MASK = "***"


def mask_secret(value: str, *, keep: int = 0) -> str:
    """Return a display-safe form of ``value``.

    With ``keep=0`` nothing of the secret survives, only its length, which is
    enough to tell "set" from "not set" while debugging.
    """
    if not value:
        return "(not set)"
    if keep <= 0:
        return f"{MASK}({len(value)} chars)"
    if len(value) <= keep:
        return MASK
    return f"{value[:keep]}{MASK}"


def mask_phone(value: str) -> str:
    """``+201234567890`` -> ``+2012*****890``: enough to recognise, not to dial."""
    if not value:
        return "(not set)"
    digits = re.sub(r"[^\d+]", "", value)
    if len(digits) <= 5:
        return MASK
    return f"{digits[:4]}{'*' * max(3, len(digits) - 7)}{digits[-3:]}"


class SecretRedactor:
    """Replace every known secret in a string with a mask.

    Used as a logging filter so a stray ``logger.info(config)`` cannot leak the
    credentials.  Longest secrets are replaced first so a secret that contains
    another one is still fully removed.
    """

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        self._secrets: list[str] = []
        for secret in secrets:
            self.add(secret)

    def add(self, secret: str | None) -> None:
        if not secret or len(secret) < 4:
            return
        if secret not in self._secrets:
            self._secrets.append(secret)
            self._secrets.sort(key=len, reverse=True)

    def redact(self, text: str) -> str:
        for secret in self._secrets:
            if secret in text:
                text = text.replace(secret, MASK)
        return text

    def __call__(self, text: str) -> str:
        return self.redact(text)


class RedactingFilter(logging.Filter):
    """Logging filter that runs a :class:`SecretRedactor` over the final message."""

    def __init__(self, redactor: SecretRedactor) -> None:
        super().__init__()
        self._redactor = redactor

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003 - logging API
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - a broken format string is not ours to fix
            return True
        cleaned = self._redactor.redact(message)
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True
