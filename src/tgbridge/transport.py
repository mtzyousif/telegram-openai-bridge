"""How the bridge actually talks to Telegram.

Two implementations:

* :class:`FakeTransport` - scripted events, used by the tests and by ``demo``
  mode so the chat UI can be tried without an account.
* :class:`TelethonTransport` - the real thing, one user session, one bot chat.

Everything interesting (reply assembly, timeouts, de-duplication) lives outside
this module, so a wrong guess about Telegram's event names here cannot corrupt
the reply logic.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Iterable
from typing import Protocol

from .events import EditedMessage, MessageDeleted, NewMessage, Typing

log = logging.getLogger(__name__)


class TransportError(RuntimeError):
    """The Telegram side failed in a way the caller should report as 502."""


class Transport(Protocol):
    """The three things the bridge needs from any transport."""

    async def connect(self) -> None: ...

    async def baseline_ids(self) -> set[int]: ...

    async def send(self, text: str) -> None: ...

    async def next_event(self, timeout: float) -> object | None: ...

    async def close(self) -> None: ...


class FakeTransport:
    """A transport driven by a script instead of a network.

    ``script`` is the list of events the "bot" will produce.  ``send`` records
    what the gateway sent so tests can assert on the prompt.  ``flood_waits``
    makes the first N sends raise a flood-wait, to test backoff.
    """

    def __init__(
        self,
        script: Iterable[object] = (),
        *,
        baseline: Iterable[int] = (),
        flood_waits: int = 0,
        event_delay: float = 0.0,
        fail_send: Exception | None = None,
    ) -> None:
        self._script: list[object] = list(script)
        self._baseline = set(baseline)
        self._flood_waits = flood_waits
        self._event_delay = event_delay
        self._fail_send = fail_send
        self.sent: list[str] = []
        self.flood_wait_slept: list[float] = []
        self.connected = False
        self.closed = False
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._primed = False

    async def connect(self) -> None:
        self.connected = True

    async def baseline_ids(self) -> set[int]:
        return set(self._baseline)

    def _prime(self) -> None:
        if self._primed:
            return
        self._primed = True
        for event in self._script:
            self._queue.put_nowait(event)

    async def send(self, text: str) -> None:
        if self._fail_send is not None:
            raise self._fail_send
        if self._flood_waits > 0:
            self._flood_waits -= 1
            self.flood_wait_slept.append(1.0)
            raise TransportError("flood wait")
        self.sent.append(text)
        self._prime()

    async def next_event(self, timeout: float) -> object | None:
        if self._event_delay:
            await asyncio.sleep(min(self._event_delay, timeout))
        try:
            return self._queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=max(0.0, timeout))
        except (asyncio.TimeoutError, TimeoutError):
            return None

    async def push(self, event: object) -> None:
        await self._queue.put(event)

    async def close(self) -> None:
        self.closed = True


class EchoTransport(FakeTransport):
    """Demo mode: answers every prompt locally so the UI can be exercised."""

    def __init__(self) -> None:
        super().__init__()
        self._counter = 0

    async def send(self, text: str) -> None:
        self.sent.append(text)
        self._counter += 1
        reply = (
            f"This is demo mode, so no Telegram account is used.\n\n"
            f"You said: {text.strip()[:400]}\n\n"
            f"Reply #{self._counter}. Start the gateway without TG_DEMO=1 to talk to the real bot."
        )
        await self._queue.put(Typing(active=True))
        await self._queue.put(NewMessage(message_id=10_000 + self._counter, text=reply))


class TelethonTransport:
    """A single Telethon user session pointed at one bot conversation.

    Only this class knows about Telethon.  It converts Telegram's events into
    the three bridge events and never logs credentials.
    """

    def __init__(
        self,
        *,
        api_id: int,
        api_hash: str,
        session_path: str,
        bot_username: str,
        flood_wait_attempts: int = 3,
        max_flood_wait: float = 120.0,
        sleep=asyncio.sleep,
    ) -> None:
        self._api_id = api_id
        self._api_hash = api_hash
        self._session_path = session_path
        self._bot_username = bot_username
        self._flood_wait_attempts = flood_wait_attempts
        self._max_flood_wait = max_flood_wait
        self._sleep = sleep
        self._client = None
        self._queue: asyncio.Queue[object] = asyncio.Queue()
        self._bot_id: int | None = None

    # -- setup ----------------------------------------------------------
    def _build_client(self):
        try:
            from telethon import TelegramClient
        except ModuleNotFoundError as exc:  # pragma: no cover - install hint
            raise TransportError("Telethon is not installed. Run: pip install -r requirements.txt") from exc
        return TelegramClient(self._session_path, self._api_id, self._api_hash)

    async def connect(self) -> None:
        from telethon import events

        self._client = self._build_client()
        await self._client.connect()
        if not await self._client.is_user_authorized():
            raise TransportError(
                "The Telegram session is not logged in. Run `python -m tgbridge login` on this machine first."
            )
        bot = await self._client.get_entity(self._bot_username)
        self._bot_id = bot.id
        self._client.add_event_handler(self._on_new, events.NewMessage(chats=bot))
        self._client.add_event_handler(self._on_edit, events.MessageEdited(chats=bot))
        self._client.add_event_handler(self._on_typing, events.UserUpdate(chats=bot))
        log.info("connected to Telegram as the configured user, talking to @%s", self._bot_username)

    # -- handlers -------------------------------------------------------
    async def _on_new(self, event) -> None:
        text = getattr(event, "raw_text", None) or getattr(event.message, "message", "") or ""
        await self._queue.put(
            NewMessage(
                message_id=int(event.message.id),
                text=text,
                outgoing=bool(getattr(event.message, "out", False)),
            )
        )

    async def _on_edit(self, event) -> None:
        text = getattr(event, "raw_text", None) or getattr(event.message, "message", "") or ""
        await self._queue.put(EditedMessage(message_id=int(event.message.id), text=text))

    async def _on_typing(self, event) -> None:
        action = getattr(event, "action", None) or getattr(getattr(event, "update", None), "action", None)
        name = type(action).__name__ if action is not None else ""
        if name.endswith("TypingAction"):
            await self._queue.put(Typing(active=True))
        elif name.endswith("CancelTypingAction"):
            await self._queue.put(Typing(active=False))

    # -- bridge surface -------------------------------------------------
    async def baseline_ids(self) -> set[int]:
        """Ids of messages already in the chat, so their edits are not our reply."""
        if self._client is None:
            return set()
        ids: set[int] = set()
        try:
            async for message in self._client.iter_messages(self._bot_id, limit=30):
                ids.add(int(message.id))
        except Exception as exc:  # pragma: no cover - network
            log.warning("could not read recent history: %s", exc)
        return ids

    async def send(self, text: str) -> None:
        if self._client is None:
            raise TransportError("Telegram client is not connected")
        for attempt in range(1, self._flood_wait_attempts + 1):
            try:
                await self._client.send_message(self._bot_id, text)
                return
            except Exception as exc:
                seconds = _flood_wait_seconds(exc)
                if seconds is None or attempt == self._flood_wait_attempts:
                    raise TransportError(f"could not send to Telegram: {type(exc).__name__}") from exc
                wait = min(seconds + 1.0, self._max_flood_wait)
                log.warning("Telegram asked us to wait %ss before sending again (attempt %s)", seconds, attempt)
                await self._sleep(wait)

    async def next_event(self, timeout: float) -> object | None:
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=max(0.0, timeout))
        except (asyncio.TimeoutError, TimeoutError):
            return None

    async def close(self) -> None:
        if self._client is not None:
            with contextlib.suppress(Exception):
                await self._client.disconnect()
            self._client = None

    # -- helpers --------------------------------------------------------
    async def login(self, phone: str, code_callback=None, password_callback=None) -> None:
        """Interactive one-time login; the code prompt happens on this machine."""
        self._client = self._build_client()
        await self._client.start(phone=phone, code_callback=code_callback, password=password_callback)


def _flood_wait_seconds(exc: BaseException) -> float | None:
    """Telegram's FloodWaitError carries the wait in ``.seconds``."""
    seconds = getattr(exc, "seconds", None)
    if seconds is None:
        return None
    try:
        return float(seconds)
    except (TypeError, ValueError):
        return None


async def iter_events(transport: Transport, *, limit: int = 0) -> AsyncIterator[object]:
    """Small helper for scripts and tests: drain events until ``limit``."""
    seen = 0
    while limit <= 0 or seen < limit:
        event = await transport.next_event(1.0)
        if event is None:
            return
        seen += 1
        yield event
