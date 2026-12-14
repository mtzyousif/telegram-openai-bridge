"""Shared fixtures.

The package lives in ``src/``, so tests put it on the path themselves: the
suite must run straight after ``git clone`` without an install step.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tgbridge.config import Settings  # noqa: E402
from tgbridge.events import NewMessage, Typing  # noqa: E402


class ManualClock:
    """A clock the script moves forward, so timeout tests are instant."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ScriptedTransport:
    """Plays ``(delay, event)`` pairs; every wait advances the manual clock.

    This is the fake the assignment asks for: it behaves like the Telegram
    transport from the bridge's point of view (ids, send, next_event with a
    timeout) without any network, account, or wall-clock dependency.
    """

    def __init__(self, clock: ManualClock, script=(), *, baseline=(), fail_send: Exception | None = None) -> None:
        self.clock = clock
        self.script: list[tuple[float, object]] = list(script)
        self.baseline = set(baseline)
        self.sent: list[str] = []
        self.connected = False
        self.closed = False
        self.fail_send = fail_send
        self.waits: list[float] = []

    async def connect(self) -> None:
        self.connected = True

    async def baseline_ids(self) -> set[int]:
        return set(self.baseline)

    async def send(self, text: str) -> None:
        if self.fail_send is not None:
            raise self.fail_send
        self.sent.append(text)

    async def next_event(self, timeout: float):
        await asyncio.sleep(0)  # a real await, so concurrent requests can interleave
        self.waits.append(timeout)
        if self.script:
            delay, event = self.script[0]
            if delay <= timeout:
                self.script.pop(0)
                self.clock.advance(delay)
                return event
        self.clock.advance(timeout)
        return None

    async def close(self) -> None:
        self.closed = True


@pytest.fixture
def clock() -> ManualClock:
    return ManualClock()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        api_id=123456,
        api_hash="0123456789abcdef0123456789abcdef",
        phone="+201234567890",
        host="127.0.0.1",
        port=8788,
        quiet_gap=2.0,
        first_reply_timeout=90.0,
        total_timeout=240.0,
    )


@pytest.fixture
def fast_settings(settings: Settings) -> Settings:
    """Short timeouts so endpoint tests do not sleep for real seconds."""
    return settings.replace(quiet_gap=0.05, first_reply_timeout=0.2, total_timeout=0.5)


@pytest.fixture
def reply_events():
    return [
        (0.0, Typing(active=True)),
        (0.3, NewMessage(message_id=101, text="Hello from the bot")),
        (0.1, Typing(active=False)),
    ]
