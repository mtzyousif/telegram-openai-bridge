"""The bridge: serialised prompts, timeouts, and error mapping."""

from __future__ import annotations

import asyncio

import pytest

from conftest import ScriptedTransport
from tgbridge.bridge import BridgeBusy, BridgeTimeout, BridgeUpstream, TelegramBridge
from tgbridge.events import EditedMessage, NewMessage, Typing


def build(settings, clock, script=(), **kwargs) -> tuple[TelegramBridge, ScriptedTransport]:
    transport = ScriptedTransport(clock, script, **kwargs)
    return TelegramBridge(transport, settings, clock=clock), transport


async def test_simple_reply(settings, clock):
    bridge, transport = build(settings, clock, [(0.1, NewMessage(5, "Hello"))])
    reply = await bridge.ask("hi")
    assert reply.text == "Hello"
    assert transport.sent == ["hi"]
    assert reply.message_ids == (5,)
    assert bridge.requests_served == 1


async def test_multi_message_reply_is_one_answer(settings, clock):
    script = [
        (0.1, NewMessage(1, "Part one.")),
        (0.2, NewMessage(2, "Part two.")),
    ]
    bridge, _ = build(settings, clock, script)
    reply = await bridge.ask("long question")
    assert reply.text == "Part one.\n\nPart two."


async def test_edited_message_replaces_the_reply(settings, clock):
    script = [
        (0.1, NewMessage(1, "helo")),
        (0.3, EditedMessage(1, "hello")),
    ]
    bridge, _ = build(settings, clock, script)
    reply = await bridge.ask("hi")
    assert reply.text == "hello"
    assert reply.edited is True


async def test_no_reply_raises_timeout(settings, clock):
    bridge, _ = build(settings, clock, [])
    with pytest.raises(BridgeTimeout):
        await bridge.ask("anyone there")


async def test_messages_already_in_the_chat_are_not_the_reply(settings, clock):
    script = [
        (0.1, NewMessage(11, "old message")),
        (0.1, NewMessage(12, "the real reply")),
    ]
    bridge, _ = build(settings, clock, script, baseline={11})
    reply = await bridge.ask("hi")
    assert reply.text == "the real reply"


async def test_empty_prompt_is_refused(settings, clock):
    bridge, _ = build(settings, clock, [])
    with pytest.raises(BridgeUpstream):
        await bridge.ask("   ")


async def test_send_failure_becomes_upstream_error(settings, clock):
    bridge, _ = build(settings, clock, [], fail_send=RuntimeError("telegram down"))
    with pytest.raises(BridgeUpstream):
        await bridge.ask("hi")


async def test_second_request_while_busy_gets_429(settings, clock):
    bridge, transport = build(settings.replace(queue_timeout=0.01), clock, [])
    await bridge._lock.acquire()  # stand in for a request still waiting on Telegram
    try:
        with pytest.raises(BridgeBusy):
            await bridge.ask("second")
    finally:
        bridge._lock.release()
    assert transport.sent == []  # the refused request never reached Telegram


async def test_requests_are_serialised(settings, clock):
    bridge, transport = build(settings, clock, [(0.1, NewMessage(1, "one"))])
    first = await bridge.ask("one")
    transport.script = [(0.1, NewMessage(2, "two"))]
    second = await bridge.ask("two")
    assert (first.text, second.text) == ("one", "two")
    assert transport.sent == ["one", "two"]


async def test_typing_extends_the_wait(settings, clock):
    script = [
        (0.1, NewMessage(1, "thinking done")),
        (0.1, Typing(active=True)),
        (3.0, Typing(active=False)),
    ]
    bridge, _ = build(settings.replace(quiet_gap=1.0), clock, script)
    reply = await bridge.ask("hi")
    assert reply.text == "thinking done"
    assert reply.saw_typing is True


async def test_connect_and_close_are_forwarded(settings, clock):
    bridge, transport = build(settings, clock, [])
    await bridge.connect()
    assert bridge.connected is True and transport.connected is True
    await bridge.close()
    assert bridge.connected is False and transport.closed is True


class TestFloodWait:
    """Telegram's FloodWaitError is handled inside the Telethon transport."""

    def test_flood_seconds_are_read_from_the_error(self):
        from tgbridge.transport import _flood_wait_seconds

        class Flood(Exception):
            seconds = 17

        assert _flood_wait_seconds(Flood()) == 17.0
        assert _flood_wait_seconds(RuntimeError("nope")) is None

    async def test_send_waits_then_retries(self):
        from tgbridge.transport import TelethonTransport

        class Flood(Exception):
            def __init__(self, seconds):
                super().__init__("flood")
                self.seconds = seconds

        class Client:
            def __init__(self):
                self.calls = 0
                self.sent = []

            async def send_message(self, entity, text):
                self.calls += 1
                if self.calls <= 2:
                    raise Flood(3)
                self.sent.append(text)

        slept: list[float] = []

        async def fake_sleep(seconds):
            slept.append(seconds)

        transport = TelethonTransport(
            api_id=1, api_hash="0" * 32, session_path="x", bot_username="bot", sleep=fake_sleep
        )
        transport._client = Client()
        transport._bot_id = 42
        await transport.send("hello")
        assert transport._client.sent == ["hello"]
        assert slept == [4.0, 4.0]

    async def test_send_gives_up_after_the_attempt_limit(self):
        from tgbridge.transport import TelethonTransport, TransportError

        class Flood(Exception):
            seconds = 5

        class Client:
            async def send_message(self, entity, text):
                raise Flood()

        async def fake_sleep(seconds):
            return None

        transport = TelethonTransport(
            api_id=1, api_hash="0" * 32, session_path="x", bot_username="bot", sleep=fake_sleep, flood_wait_attempts=2
        )
        transport._client = Client()
        transport._bot_id = 42
        with pytest.raises(TransportError):
            await transport.send("hello")
