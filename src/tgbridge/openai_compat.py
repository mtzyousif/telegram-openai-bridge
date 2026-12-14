"""The OpenAI-shaped surface: request parsing, prompt building, responses.

Everything here is pure: give it a request body, get a prompt string or a
response dict.  That keeps the HTTP layer thin and lets the tests cover the
awkward cases (multimodal content parts, several turns, no user message).
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

DEFAULT_MODEL = "telegram-bot"
MAX_PROMPT_CHARS = 100_000


class RequestError(ValueError):
    """A malformed or unsupported request body."""


@dataclass(frozen=True)
class ChatMessage:
    role: str
    text: str


def extract_text(content: object) -> str:
    """Pull plain text out of an OpenAI ``content`` field.

    OpenAI allows either a string or a list of parts (``{"type":"text",...}``).
    Non-text parts are ignored: a Telegram bot cannot look at an image.
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        pieces: list[str] = []
        for part in content:
            if isinstance(part, str):
                pieces.append(part)
            elif isinstance(part, dict):
                if part.get("type") in (None, "text", "input_text") and isinstance(part.get("text"), str):
                    pieces.append(part["text"])
        return "\n".join(pieces)
    if isinstance(content, dict) and isinstance(content.get("text"), str):
        return content["text"]
    return ""


def parse_messages(body: object) -> list[ChatMessage]:
    if not isinstance(body, dict):
        raise RequestError("request body must be a JSON object")
    raw = body.get("messages")
    if not isinstance(raw, list) or not raw:
        raise RequestError("`messages` must be a non-empty array")
    messages: list[ChatMessage] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise RequestError(f"messages[{index}] must be an object")
        role = item.get("role")
        if not isinstance(role, str) or not role:
            raise RequestError(f"messages[{index}].role is required")
        if role not in ("system", "developer", "user", "assistant", "tool"):
            raise RequestError(f"messages[{index}].role {role!r} is not supported")
        messages.append(ChatMessage(role=role, text=extract_text(item.get("content"))))
    return messages


def last_user_text(messages: Sequence[ChatMessage]) -> str:
    for message in reversed(messages):
        if message.role == "user" and message.text.strip():
            return message.text.strip()
    raise RequestError("no user message with text was found in `messages`")


def build_prompt(messages: Sequence[ChatMessage], mode: str = "last") -> str:
    """Turn an OpenAI conversation into the one message we send to Telegram.

    ``last`` sends only the newest user message.  The bot keeps its own session
    history on Telegram, so resending the transcript would duplicate it.
    ``transcript`` sends the whole conversation, for when you want a stateless
    answer (for example after the bot's own session was cleared).
    """
    if mode not in ("last", "transcript"):
        raise RequestError(f"unknown prompt mode {mode!r}")
    if mode == "last":
        prompt = last_user_text(messages)
        system = "\n\n".join(m.text.strip() for m in messages if m.role in ("system", "developer") and m.text.strip())
        return f"{system}\n\n{prompt}" if system else prompt

    lines: list[str] = []
    system = "\n\n".join(m.text.strip() for m in messages if m.role in ("system", "developer") and m.text.strip())
    if system:
        lines.append(f"Instructions:\n{system}")
    turns: list[str] = []
    for message in messages:
        if message.role in ("system", "developer"):
            continue
        label = {"user": "User", "assistant": "Assistant", "tool": "Tool"}.get(message.role, message.role.title())
        if message.text.strip():
            turns.append(f"{label}: {message.text.strip()}")
    if not turns:
        raise RequestError("no user message with text was found in `messages`")
    lines.append("Conversation so far:\n" + "\n\n".join(turns))
    lines.append("Reply to the last User message.")
    prompt = "\n\n".join(lines)
    if len(prompt) > MAX_PROMPT_CHARS:
        raise RequestError("conversation is too long to send to Telegram")
    return prompt


def chunk_text(text: str, size: int = 240) -> list[str]:
    """Split a finished reply into streaming deltas.

    Telegram hands us the whole answer at once, so "streaming" means slicing it
    for clients that expect deltas.  Splitting on whitespace keeps words whole.
    """
    if size <= 0:
        raise ValueError("size must be positive")
    if len(text) <= size:
        return [text] if text else []
    chunks: list[str] = []
    current = ""
    for token in text.split(" "):
        candidate = f"{current} {token}" if current else token
        if len(candidate) > size and current:
            chunks.append(current + " ")
            current = token
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def new_completion_id() -> str:
    return f"chatcmpl-{uuid.uuid4().hex[:24]}"


def models_payload(model: str, *, created: int | None = None) -> dict[str, object]:
    created = int(created if created is not None else time.time())
    entries = [model]
    if DEFAULT_MODEL not in entries:
        entries.append(DEFAULT_MODEL)
    return {
        "object": "list",
        "data": [
            {"id": name, "object": "model", "created": created, "owned_by": "telegram-bridge"}
            for name in entries
        ],
    }


def completion_payload(
    *,
    model: str,
    text: str,
    prompt: str,
    completion_id: str | None = None,
    created: int | None = None,
) -> dict[str, object]:
    created = int(created if created is not None else time.time())
    return {
        "id": completion_id or new_completion_id(),
        "object": "chat.completion",
        "created": created,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": estimate_tokens(prompt),
            "completion_tokens": estimate_tokens(text),
            "total_tokens": estimate_tokens(prompt) + estimate_tokens(text),
        },
    }


def estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 characters per token.  Documented as an estimate."""
    return max(1, (len(text) + 3) // 4) if text else 0


def sse_events(payload: dict[str, object], text: str, *, chunk_size: int = 240) -> Iterable[str]:
    """Yield the SSE frames for one completion, ending with ``[DONE]``."""
    completion_id = str(payload["id"])
    model = str(payload["model"])
    created = int(payload["created"])  # type: ignore[arg-type]
    base = {
        "id": completion_id,
        "object": "chat.completion.chunk",
        "created": created,
        "model": model,
    }
    first = {**base, "choices": [{"index": 0, "delta": {"role": "assistant", "content": ""}, "finish_reason": None}]}
    yield f"data: {json.dumps(first, ensure_ascii=False)}\n\n"
    for chunk in chunk_text(text, chunk_size):
        frame = {**base, "choices": [{"index": 0, "delta": {"content": chunk}, "finish_reason": None}]}
        yield f"data: {json.dumps(frame, ensure_ascii=False)}\n\n"
    final = {**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
    yield f"data: {json.dumps(final, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"


def error_payload(message: str, *, error_type: str = "invalid_request_error", code: str | None = None) -> dict[str, object]:
    return {"error": {"message": message, "type": error_type, "code": code}}
