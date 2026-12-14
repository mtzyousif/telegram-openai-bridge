"""Turn a stream of Telegram events into one finished reply.

This is the part that naive bridges get wrong, so it is pure logic with no
network in it: the bridge feeds it events and asks "are we done yet?".  It
handles multi-part replies, edited messages, deleted messages, typing
indicators that never stop, duplicate delivery, and the two timeouts.
"""

from __future__ import annotations

from dataclasses import dataclass

from .events import EditedMessage, MessageDeleted, NewMessage, Typing

WAITING = "waiting"
COMPLETE = "complete"
TIMEOUT_NO_REPLY = "timeout_no_reply"
TIMEOUT_TOTAL = "timeout_total"


@dataclass
class Part:
    """One bot message inside the reply, in the order it first arrived."""

    message_id: int
    text: str
    first_seen: float
    updated: float
    edited: bool = False

    @property
    def renderable(self) -> str:
        return self.text.strip()


class ReplyAssembler:
    """Collects the bot's messages until the conversation goes quiet.

    The completion rule is: at least one non-empty part, nobody typing, and no
    event for ``quiet_gap`` seconds.  Telegram has no "reply finished" signal,
    so a quiet gap is the only honest one; the typing indicator tightens it.
    """

    def __init__(
        self,
        *,
        quiet_gap: float = 2.0,
        typing_stale_after: float = 6.0,
        first_reply_timeout: float = 90.0,
        total_timeout: float = 240.0,
        duplicate_window: float = 5.0,
        ignore_ids: frozenset[int] | set[int] = frozenset(),
    ) -> None:
        self.quiet_gap = quiet_gap
        self.typing_stale_after = typing_stale_after
        self.first_reply_timeout = first_reply_timeout
        self.total_timeout = total_timeout
        self.duplicate_window = duplicate_window
        self._ignore = frozenset(ignore_ids)
        self._parts: dict[int, Part] = {}
        self._order: list[int] = []
        self._typing_until = 0.0
        self._last_activity = 0.0
        self._started_at = 0.0
        self.saw_typing = False
        self.duplicates_ignored = 0
        self.edits_applied = 0

    # -- lifecycle ------------------------------------------------------
    def start(self, now: float) -> None:
        self._started_at = now
        self._last_activity = now

    @property
    def started_at(self) -> float:
        return self._started_at

    # -- events ---------------------------------------------------------
    def apply(self, event: object, now: float) -> None:
        if isinstance(event, NewMessage):
            self._on_new(event, now)
        elif isinstance(event, EditedMessage):
            self._on_edit(event, now)
        elif isinstance(event, Typing):
            self._on_typing(event, now)
        elif isinstance(event, MessageDeleted):
            self._on_delete(event, now)

    def _on_new(self, event: NewMessage, now: float) -> None:
        if event.message_id in self._ignore or event.outgoing:
            return
        if event.message_id in self._parts:
            # Telethon can deliver the same message twice after a reconnect.
            self.duplicates_ignored += 1
            return
        if self._is_repeat_of_last(event.text, now):
            self.duplicates_ignored += 1
            return
        self._parts[event.message_id] = Part(
            message_id=event.message_id, text=event.text, first_seen=now, updated=now
        )
        self._order.append(event.message_id)
        self._last_activity = now
        # A new message means any earlier typing burst is over.
        self._typing_until = 0.0

    def _is_repeat_of_last(self, text: str, now: float) -> bool:
        if not self._order:
            return False
        last = self._parts[self._order[-1]]
        return (
            text.strip() != ""
            and text.strip() == last.text.strip()
            and (now - last.updated) <= self.duplicate_window
        )

    def _on_edit(self, event: EditedMessage, now: float) -> None:
        if event.message_id in self._ignore:
            return
        part = self._parts.get(event.message_id)
        if part is None:
            # Editing a message that arrived before the request: not our reply.
            return
        if part.text == event.text:
            return
        part.text = event.text
        part.updated = now
        part.edited = True
        self.edits_applied += 1
        self._last_activity = now
        self._typing_until = 0.0

    def _on_delete(self, event: MessageDeleted, now: float) -> None:
        removed = False
        for message_id in event.message_ids:
            if self._parts.pop(message_id, None) is not None:
                self._order.remove(message_id)
                removed = True
        if removed:
            self._last_activity = now

    def _on_typing(self, event: Typing, now: float) -> None:
        if event.active:
            self.saw_typing = True
            self._typing_until = now + self.typing_stale_after
        else:
            self._typing_until = 0.0
        self._last_activity = now

    # -- state ----------------------------------------------------------
    def is_typing(self, now: float) -> bool:
        return now < self._typing_until

    @property
    def parts(self) -> list[Part]:
        return [self._parts[i] for i in self._order]

    @property
    def message_ids(self) -> tuple[int, ...]:
        return tuple(self._order)

    def render(self) -> str:
        chunks = [part.renderable for part in self.parts if part.renderable]
        return "\n\n".join(chunks)

    @property
    def edited(self) -> bool:
        return any(part.edited for part in self.parts)

    def outcome(self, now: float) -> str:
        """Decide whether the reply is finished, still coming, or late."""
        if now - self._started_at >= self.total_timeout:
            return TIMEOUT_TOTAL
        if self.render():
            if self.is_typing(now):
                return WAITING
            if (now - self._last_activity) >= self.quiet_gap:
                return COMPLETE
            return WAITING
        if now - self._started_at >= self.first_reply_timeout:
            return TIMEOUT_NO_REPLY
        return WAITING

    def wait_hint(self, now: float) -> float:
        """How long the caller may sleep before checking again."""
        if self.is_typing(now):
            return max(0.1, self._typing_until - now)
        if self.render():
            return max(0.05, self.quiet_gap - (now - self._last_activity))
        return max(0.05, min(self.quiet_gap, self.first_reply_timeout - (now - self._started_at)))
