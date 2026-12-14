"""Logs must never carry the api_hash, the token, or the phone number."""

from __future__ import annotations

import logging

from tgbridge.config import Settings
from tgbridge.logsetup import build_redactor
from tgbridge.redact import MASK, RedactingFilter, SecretRedactor, mask_phone, mask_secret


def test_mask_secret_hides_value_but_shows_length():
    assert mask_secret("abcdefghij") == f"{MASK}(10 chars)"
    assert mask_secret("") == "(not set)"


def test_mask_phone_keeps_country_code_and_tail():
    masked = mask_phone("+201234567890")
    assert masked.startswith("+201")
    assert masked.endswith("890")
    assert "234567" not in masked


def test_redactor_replaces_every_occurrence():
    redactor = SecretRedactor(["hunter2hunter2"])
    assert redactor.redact("a hunter2hunter2 b hunter2hunter2") == f"a {MASK} b {MASK}"


def test_redactor_ignores_very_short_secrets():
    redactor = SecretRedactor(["ab"])
    assert redactor.redact("ab") == "ab"


def test_redactor_prefers_the_longest_secret():
    redactor = SecretRedactor(["abcd", "abcdefgh"])
    assert redactor.redact("abcdefgh") == MASK


def test_logging_filter_scrubs_the_formatted_message(caplog):
    redactor = SecretRedactor(["topsecretvalue"])
    logger = logging.getLogger("tgbridge.test.redact")
    logger.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.addFilter(RedactingFilter(redactor))
    logger.addHandler(handler)
    try:
        with caplog.at_level(logging.INFO):
            logger.info("token is %s", "topsecretvalue")
    finally:
        logger.removeHandler(handler)
    assert "topsecretvalue" not in caplog.text
    assert MASK in caplog.text


def test_settings_redactor_covers_all_three_secrets():
    settings = Settings(api_id=1, api_hash="0123456789abcdef", phone="+201234567890", token="tokentokentoken")
    redactor = build_redactor(settings)
    line = f"hash={settings.api_hash} token={settings.token} phone={settings.phone}"
    cleaned = redactor.redact(line)
    assert settings.api_hash not in cleaned
    assert settings.token not in cleaned
    assert settings.phone not in cleaned
