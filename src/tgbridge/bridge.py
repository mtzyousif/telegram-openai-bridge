"""The bridge: one prompt in, one finished reply out.

Requests are serialised on purpose.  A Telegram bot chat is a single
conversation with a single history, so two prompts in flight would interleave
their replies and neither caller could tell which text was theirs.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .assembler import COMPLETE, TIMEOUT_NO_REPLY, TIMEOUT_TOTAL, ReplyAssembler
from .config import Settings
from .transport import Transport, TransportError

log = logging.getLogger(__name__)


class BridgeError(RuntimeError):
    """Base class for anything that should become an HTTP error."""

    status_code = 500
    error_type = "server_error"
    code = "bridge_error"


class BridgeBusy(BridgeError):
    status_code = 429
    error_type = "rate_limit_error"
    code = "bridge_busy"


class BridgeTimeout(BridgeError):
    status_code = 504
    error_type = "timeout_error"
    code = "telegram_timeout"


class BridgeEmptyReply(BridgeError):
    status_code = 502
    error_type = "upstream_error"
    code = "empty_reply"


class BridgeUpstream(BridgeError):
    status_code = 502
    error_type = "upstream_error"
    code = "telegram_error"


@dataclass
class Reply:
    text: str
    message_ids: tuple[int, ...] = field(default_factory=tuple)
    elapsed: float = 0.0
    edited: bool = False
    saw_typing: bool = False


class TelegramBridge:
    """Serialises prompts and assembles the bot's answer."""

    def __init__(
        self,
        transport: Transport,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], "asyncio.Future | object"] = asyncio.sleep,
    ) -> None:
        self._transport = transport
        self._settings = settings
        self._clock = clock
        self._sleep = sleep
        self._lock = asyncio.Lock()
        self._connected = False
        self.requests_served = 0

    @property
    def transport(self) -> Transport:
        return self._transport

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        await self._transport.connect()
        self._connected = True

    async def close(self) -> None:
        await self._transport.close()
        self._connected = False

    async def ask(self, prompt: str) -> Reply:
        prompt = prompt.strip()
        if not prompt:
            raise BridgeUpstream("empty prompt")
        try:
            await asyncio.wait_for(self._lock.acquire(), timeout=self._settings.queue_timeout)
        except (asyncio.TimeoutError, TimeoutError) as exc:
            raise BridgeBusy(
                "Another request is still waiting for its Telegram reply. Try again in a moment."
            ) from exc
        try:
            return await self._ask(prompt)
        finally:
            self._lock.release()

    async def _ask(self, prompt: str) -> Reply:
        started = self._clock()
        try:
            baseline = await self._transport.baseline_ids()
        except TransportError as exc:
            raise BridgeUpstream(str(exc)) from exc
        except Exception as exc:
            raise BridgeUpstream(f"could not read chat history: {type(exc).__name__}") from exc

        assembler = ReplyAssembler(
            quiet_gap=self._settings.quiet_gap,
            first_reply_timeout=self._settings.first_reply_timeout,
            total_timeout=self._settings.total_timeout,
            ignore_ids=frozenset(baseline),
        )
        assembler.start(started)

        try:
            await self._transport.send(prompt)
        except TransportError as exc:
            raise BridgeUpstream(str(exc)) from exc
        except Exception as exc:
            # A transport is third-party code: never let it escape as a 500.
            raise BridgeUpstream(f"could not send to Telegram: {type(exc).__name__}") from exc

        while True:
            now = self._clock()
            state = assembler.outcome(now)
            if state == COMPLETE:
                break
            if state == TIMEOUT_NO_REPLY:
                raise BridgeTimeout(
                    f"The bot did not answer within {self._settings.first_reply_timeout:.0f}s."
                )
            if state == TIMEOUT_TOTAL:
                raise BridgeTimeout(
                    f"The reply was still arriving after {self._settings.total_timeout:.0f}s."
                )
            wait = assembler.wait_hint(now)
            try:
                event = await self._transport.next_event(timeout=wait)
            except TransportError as exc:
                raise BridgeUpstream(str(exc)) from exc
            except Exception as exc:
                raise BridgeUpstream(f"Telegram event stream failed: {type(exc).__name__}") from exc
            except asyncio.CancelledError:  # pragma: no cover - shutdown
                raise
            if event is not None:
                assembler.apply(event, self._clock())

        text = assembler.render()
        elapsed = self._clock() - started
        self.requests_served += 1
        log.info(
            "reply assembled: %s chars from %s message(s) in %.1fs",
            len(text),
            len(assembler.parts),
            elapsed,
        )
        return Reply(
            text=text,
            message_ids=assembler.message_ids,
            elapsed=elapsed,
            edited=assembler.edited,
            saw_typing=assembler.saw_typing,
        )

    async def cancel_typing(self) -> None:  # pragma: no cover - best effort
        """Nothing to do by default; kept so the server can call it on shutdown."""
        return None
