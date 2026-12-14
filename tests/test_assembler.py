"""Reply assembly: the behaviour that breaks naive bridges."""

from __future__ import annotations

import pytest

from tgbridge.assembler import COMPLETE, TIMEOUT_NO_REPLY, TIMEOUT_TOTAL, WAITING, ReplyAssembler
from tgbridge.events import EditedMessage, MessageDeleted, NewMessage, Typing


def make(**kwargs) -> ReplyAssembler:
    defaults = dict(quiet_gap=2.0, typing_stale_after=6.0, first_reply_timeout=30.0, total_timeout=120.0)
    defaults.update(kwargs)
    assembler = ReplyAssembler(**defaults)
    assembler.start(100.0)
    return assembler


class TestSingleReply:
    def test_waits_until_the_quiet_gap_passes(self):
        asm = make()
        asm.apply(NewMessage(1, "hi"), now=101.0)
        assert asm.outcome(101.5) == WAITING
        assert asm.outcome(103.1) == COMPLETE

    def test_renders_the_text(self):
        asm = make()
        asm.apply(NewMessage(1, "  hello  "), now=101.0)
        assert asm.render() == "hello"

    def test_no_reply_times_out(self):
        asm = make(first_reply_timeout=10.0)
        assert asm.outcome(105.0) == WAITING
        assert asm.outcome(110.0) == TIMEOUT_NO_REPLY

    def test_total_timeout_wins_even_with_text(self):
        asm = make(total_timeout=20.0, quiet_gap=60.0)
        asm.apply(NewMessage(1, "partial"), now=101.0)
        assert asm.outcome(120.5) == TIMEOUT_TOTAL


class TestMultiPart:
    def test_parts_are_joined_in_arrival_order(self):
        asm = make()
        asm.apply(NewMessage(1, "first"), now=101.0)
        asm.apply(NewMessage(2, "second"), now=101.5)
        asm.apply(NewMessage(3, "third"), now=102.0)
        assert asm.render() == "first\n\nsecond\n\nthird"
        assert asm.outcome(102.5) == WAITING  # quiet gap restarts with each part
        assert asm.outcome(104.1) == COMPLETE

    def test_empty_media_only_part_does_not_break_the_join(self):
        asm = make()
        asm.apply(NewMessage(1, "text"), now=101.0)
        asm.apply(NewMessage(2, ""), now=101.2)
        assert asm.render() == "text"
        assert asm.outcome(103.5) == COMPLETE


class TestEdits:
    def test_edit_replaces_the_text(self):
        asm = make()
        asm.apply(NewMessage(1, "helo"), now=101.0)
        asm.apply(EditedMessage(1, "hello world"), now=101.4)
        assert asm.render() == "hello world"
        assert asm.edited is True

    def test_edit_restarts_the_quiet_gap(self):
        asm = make()
        asm.apply(NewMessage(1, "draft"), now=101.0)
        asm.apply(EditedMessage(1, "final"), now=102.5)
        assert asm.outcome(103.0) == WAITING
        assert asm.outcome(104.6) == COMPLETE

    def test_edit_of_an_unknown_message_is_ignored(self):
        asm = make()
        asm.apply(EditedMessage(999, "not ours"), now=101.0)
        assert asm.render() == ""
        assert asm.outcome(101.0) == WAITING

    def test_identical_edit_is_not_counted(self):
        asm = make()
        asm.apply(NewMessage(1, "same"), now=101.0)
        asm.apply(EditedMessage(1, "same"), now=101.1)
        assert asm.edits_applied == 0

    def test_edit_to_empty_removes_the_text(self):
        asm = make()
        asm.apply(NewMessage(1, "oops"), now=101.0)
        asm.apply(EditedMessage(1, ""), now=101.2)
        assert asm.render() == ""
        assert asm.outcome(140.0) == TIMEOUT_NO_REPLY


class TestDeletes:
    def test_deleted_part_disappears(self):
        asm = make()
        asm.apply(NewMessage(1, "keep"), now=101.0)
        asm.apply(NewMessage(2, "delete me"), now=101.1)
        asm.apply(MessageDeleted((2,)), now=101.2)
        assert asm.render() == "keep"


class TestTyping:
    def test_typing_keeps_the_reply_open(self):
        asm = make(quiet_gap=1.0, typing_stale_after=6.0)
        asm.apply(NewMessage(1, "part one"), now=101.0)
        asm.apply(Typing(active=True), now=102.5)
        assert asm.outcome(104.0) == WAITING
        assert asm.saw_typing is True

    def test_typing_that_never_stops_eventually_expires(self):
        asm = make(quiet_gap=1.0, typing_stale_after=6.0)
        asm.apply(NewMessage(1, "text"), now=101.0)
        asm.apply(Typing(active=True), now=101.0)
        assert asm.outcome(105.0) == WAITING
        assert asm.outcome(108.5) == COMPLETE

    def test_typing_cancel_releases_immediately(self):
        asm = make(quiet_gap=1.0)
        asm.apply(NewMessage(1, "text"), now=101.0)
        asm.apply(Typing(active=True), now=101.0)
        asm.apply(Typing(active=False), now=101.2)
        assert asm.outcome(102.4) == COMPLETE


class TestDeduplication:
    def test_same_message_id_twice_counts_once(self):
        asm = make()
        asm.apply(NewMessage(1, "hello"), now=101.0)
        asm.apply(NewMessage(1, "hello"), now=101.1)
        assert asm.render() == "hello"
        assert asm.duplicates_ignored == 1

    def test_identical_text_within_the_window_is_dropped(self):
        asm = make(duplicate_window=5.0)
        asm.apply(NewMessage(1, "ok"), now=101.0)
        asm.apply(NewMessage(2, "ok"), now=102.0)
        assert asm.render() == "ok"

    def test_identical_text_after_the_window_is_kept(self):
        asm = make(duplicate_window=1.0)
        asm.apply(NewMessage(1, "ok"), now=101.0)
        asm.apply(NewMessage(2, "ok"), now=110.0)
        assert asm.render() == "ok\n\nok"

    def test_outgoing_messages_are_ignored(self):
        asm = make()
        asm.apply(NewMessage(1, "my own prompt", outgoing=True), now=101.0)
        assert asm.render() == ""

    def test_baseline_ids_are_ignored(self):
        asm = make(ignore_ids=frozenset({7}))
        asm.apply(NewMessage(7, "old message"), now=101.0)
        asm.apply(NewMessage(8, "the reply"), now=101.1)
        assert asm.render() == "the reply"


class TestWaitHint:
    def test_hint_is_never_negative(self):
        asm = make()
        asm.apply(NewMessage(1, "x"), now=101.0)
        assert asm.wait_hint(105.0) > 0

    def test_hint_tracks_typing(self):
        asm = make(typing_stale_after=6.0)
        asm.apply(Typing(active=True), now=101.0)
        assert asm.wait_hint(102.0) == pytest.approx(5.0)
