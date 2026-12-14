"""The OpenAI-shaped pieces: message parsing, prompt building, responses."""

from __future__ import annotations

import json

import pytest

from tgbridge.openai_compat import (
    ChatMessage,
    RequestError,
    build_prompt,
    chunk_text,
    completion_payload,
    error_payload,
    estimate_tokens,
    extract_text,
    models_payload,
    parse_messages,
    sse_events,
)


class TestExtractText:
    def test_string(self):
        assert extract_text("hello") == "hello"

    def test_none(self):
        assert extract_text(None) == ""

    def test_parts_list_keeps_only_text(self):
        content = [
            {"type": "text", "text": "look"},
            {"type": "image_url", "image_url": {"url": "http://x/y.png"}},
            {"type": "text", "text": "here"},
        ]
        assert extract_text(content) == "look\nhere"

    def test_plain_strings_inside_a_list(self):
        assert extract_text(["a", "b"]) == "a\nb"

    def test_dict_with_text(self):
        assert extract_text({"text": "solo"}) == "solo"

    def test_unknown_type(self):
        assert extract_text(42) == ""


class TestParseMessages:
    def test_happy_path(self):
        body = {"messages": [{"role": "user", "content": "hi"}]}
        assert parse_messages(body) == [ChatMessage(role="user", text="hi")]

    def test_body_must_be_an_object(self):
        with pytest.raises(RequestError):
            parse_messages([])

    def test_messages_must_be_present(self):
        with pytest.raises(RequestError, match="messages"):
            parse_messages({})

    def test_messages_must_not_be_empty(self):
        with pytest.raises(RequestError, match="messages"):
            parse_messages({"messages": []})

    def test_role_is_required(self):
        with pytest.raises(RequestError, match="role"):
            parse_messages({"messages": [{"content": "hi"}]})

    def test_unknown_role_is_refused(self):
        with pytest.raises(RequestError, match="not supported"):
            parse_messages({"messages": [{"role": "wizard", "content": "hi"}]})

    def test_non_object_message_is_refused(self):
        with pytest.raises(RequestError):
            parse_messages({"messages": ["hi"]})


class TestBuildPrompt:
    def test_last_mode_sends_only_the_newest_user_message(self):
        messages = [
            ChatMessage("user", "old question"),
            ChatMessage("assistant", "old answer"),
            ChatMessage("user", "new question"),
        ]
        assert build_prompt(messages, "last") == "new question"

    def test_last_mode_prefixes_a_system_message(self):
        messages = [ChatMessage("system", "be brief"), ChatMessage("user", "hi")]
        assert build_prompt(messages, "last") == "be brief\n\nhi"

    def test_transcript_mode_keeps_the_conversation(self):
        messages = [
            ChatMessage("system", "be brief"),
            ChatMessage("user", "one"),
            ChatMessage("assistant", "two"),
            ChatMessage("user", "three"),
        ]
        prompt = build_prompt(messages, "transcript")
        assert "be brief" in prompt
        assert "User: one" in prompt
        assert "Assistant: two" in prompt
        assert "User: three" in prompt

    def test_no_user_text_is_an_error(self):
        with pytest.raises(RequestError, match="no user message"):
            build_prompt([ChatMessage("assistant", "hello")], "last")

    def test_unknown_mode_is_an_error(self):
        with pytest.raises(RequestError, match="prompt mode"):
            build_prompt([ChatMessage("user", "hi")], "telepathy")

    def test_empty_user_text_does_not_count(self):
        with pytest.raises(RequestError):
            build_prompt([ChatMessage("user", "   ")], "last")


class TestChunkText:
    def test_short_text_is_one_chunk(self):
        assert chunk_text("hello", 100) == ["hello"]

    def test_empty_text_has_no_chunks(self):
        assert chunk_text("", 100) == []

    def test_words_are_not_split(self):
        text = "alpha beta gamma delta"
        chunks = chunk_text(text, 12)
        assert all(len(chunk) <= 12 for chunk in chunks)
        assert "".join(chunks).split() == text.split()

    def test_bad_size_is_refused(self):
        with pytest.raises(ValueError):
            chunk_text("x", 0)


class TestPayloads:
    def test_models_payload_shape(self):
        payload = models_payload("telegram-bot", created=1)
        assert payload["object"] == "list"
        assert payload["data"][0]["id"] == "telegram-bot"
        assert payload["data"][0]["object"] == "model"

    def test_completion_payload_shape(self):
        payload = completion_payload(model="telegram-bot", text="hi there", prompt="hello")
        assert payload["object"] == "chat.completion"
        assert payload["choices"][0]["message"]["content"] == "hi there"
        assert payload["choices"][0]["finish_reason"] == "stop"
        assert payload["usage"]["total_tokens"] >= payload["usage"]["completion_tokens"]

    def test_error_payload_shape(self):
        payload = error_payload("bad", error_type="invalid_request_error", code="x")
        assert payload["error"] == {"message": "bad", "type": "invalid_request_error", "code": "x"}

    def test_token_estimate(self):
        assert estimate_tokens("") == 0
        assert estimate_tokens("abcd") == 1
        assert estimate_tokens("a" * 40) == 10


class TestSse:
    def test_frames_end_with_done(self):
        payload = completion_payload(model="m", text="hello world", prompt="hi", created=5)
        frames = list(sse_events(payload, "hello world", chunk_size=6))
        assert frames[-1] == "data: [DONE]\n\n"
        assert frames[0].startswith("data: {")

    def test_deltas_rebuild_the_reply(self):
        text = "the quick brown fox jumps over the lazy dog"
        payload = completion_payload(model="m", text=text, prompt="hi", created=5)
        rebuilt = ""
        for frame in list(sse_events(payload, text, chunk_size=8))[:-1]:
            data = json.loads(frame[len("data: "):])
            delta = data["choices"][0]["delta"]
            rebuilt += delta.get("content", "")
        assert rebuilt == text

    def test_finish_reason_is_last(self):
        payload = completion_payload(model="m", text="x", prompt="y", created=5)
        frames = list(sse_events(payload, "x"))
        last = json.loads(frames[-2][len("data: "):])
        assert last["choices"][0]["finish_reason"] == "stop"
        assert last["object"] == "chat.completion.chunk"
