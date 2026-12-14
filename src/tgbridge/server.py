"""The HTTP app: OpenAI-compatible API, a small chat API, and the PWA."""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .bridge import BridgeError, TelegramBridge
from .config import Settings
from .openai_compat import (
    RequestError,
    build_prompt,
    completion_payload,
    error_payload,
    models_payload,
    parse_messages,
    sse_events,
)
from .security import SecurityMiddleware
from .transport import EchoTransport, TelethonTransport, Transport

log = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).parent / "static"


def default_transport(settings: Settings) -> Transport:
    if settings.demo:
        return EchoTransport()
    return TelethonTransport(
        api_id=settings.api_id,
        api_hash=settings.api_hash,
        session_path=str(settings.session_path),
        bot_username=settings.bot_username,
    )


def create_app(
    settings: Settings,
    *,
    transport: Transport | None = None,
    bridge: TelegramBridge | None = None,
) -> FastAPI:
    settings = settings.validate()
    bridge = bridge or TelegramBridge(transport or default_transport(settings), settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await bridge.connect()
        log.info("gateway ready on http://%s:%s", settings.host, settings.port)
        try:
            yield
        finally:
            await bridge.close()

    app = FastAPI(
        title="Telegram OpenAI Bridge",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.bridge = bridge

    @app.exception_handler(RequestError)
    async def _request_error(_request: Request, exc: RequestError) -> JSONResponse:
        return JSONResponse(error_payload(str(exc)), status_code=400)

    @app.exception_handler(BridgeError)
    async def _bridge_error(_request: Request, exc: BridgeError) -> JSONResponse:
        return JSONResponse(
            error_payload(str(exc), error_type=exc.error_type, code=exc.code),
            status_code=exc.status_code,
        )

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "telegram": "connected" if bridge.connected else "disconnected",
                "demo": settings.demo,
            }
        )

    @app.get("/api/status")
    async def status() -> JSONResponse:
        return JSONResponse(
            {
                "auth_required": bool(settings.token),
                "model": settings.model_name,
                "demo": settings.demo,
                "bot": settings.bot_username,
                "connected": bridge.connected,
                "requests_served": bridge.requests_served,
            }
        )

    @app.get("/v1/models")
    async def models() -> JSONResponse:
        return JSONResponse(models_payload(settings.model_name))

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        body = await _json_body(request)
        messages = parse_messages(body)
        prompt = build_prompt(messages, settings.prompt_mode)
        model = body.get("model") if isinstance(body.get("model"), str) else settings.model_name
        reply = await bridge.ask(prompt)
        payload = completion_payload(model=str(model), text=reply.text, prompt=prompt)
        if _truthy(body.get("stream")):
            return StreamingResponse(
                sse_events(payload, reply.text),
                media_type="text/event-stream",
                headers={"cache-control": "no-cache", "x-accel-buffering": "no", "connection": "keep-alive"},
            )
        return JSONResponse(payload)

    @app.post("/api/chat")
    async def chat(request: Request) -> JSONResponse:
        body = await _json_body(request)
        message = body.get("message")
        if not isinstance(message, str) or not message.strip():
            raise RequestError("`message` must be a non-empty string")
        reply = await bridge.ask(message)
        return JSONResponse(
            {
                "reply": reply.text,
                "elapsed_ms": int(reply.elapsed * 1000),
                "message_ids": list(reply.message_ids),
                "edited": reply.edited,
            }
        )

    # -- static app shell ----------------------------------------------
    @app.get("/sw.js")
    async def service_worker() -> Response:
        return FileResponse(
            STATIC_DIR / "sw.js",
            media_type="text/javascript",
            headers={"service-worker-allowed": "/", "cache-control": "no-cache"},
        )

    @app.get("/manifest.webmanifest")
    async def manifest() -> Response:
        return FileResponse(STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json")

    app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")
    app.add_middleware(SecurityMiddleware, settings=settings)
    return app


async def _json_body(request: Request) -> dict:
    raw = await request.body()
    if not raw:
        raise RequestError("request body is empty; send a JSON object")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RequestError(f"request body is not valid JSON: {exc.msg}") from exc
    if not isinstance(body, dict):
        raise RequestError("request body must be a JSON object")
    return body


def _truthy(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes")
    return False
