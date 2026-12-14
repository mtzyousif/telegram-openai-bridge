"""The small vocabulary the bridge understands.

Every transport (real Telegram or a test fake) turns whatever it receives into
these three events.  Keeping them this narrow is what makes the reply logic
testable without a Telegram account.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NewMessage:
    """A chat message that arrived in the watched conversation."""

    message_id: int
    text: str
    outgoing: bool = False


@dataclass(frozen=True)
class EditedMessage:
    """An earlier message was edited.  Telegram sends this instead of a new one."""

    message_id: int
    text: str


@dataclass(frozen=True)
class Typing:
    """The other side started or stopped typing."""

    active: bool


@dataclass(frozen=True)
class MessageDeleted:
    """An earlier message was deleted; it must not appear in the reply."""

    message_ids: tuple[int, ...]
