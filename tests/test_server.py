"""HTTP surface: endpoints, streaming, and the safety refusals."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from conftest import ManualClock, ScriptedTransport
from tgbridge.bridge import TelegramBridge
from tgbridge.config import Settings
from tgbridge.events import NewMessage
from tgbridge.server import create_app

HOST_HEADERS = {"host": "testserver"}


@pytest.fixture
def make_client(fast_settings):
    created: list[TestClient] = []

    def factory(script=(), *, token="", fail_send=None, settings=None):
        clock = ManualClock()
        transport = ScriptedTransport(clock, script, fail_send=fail_send)
        cfg = (settings or fast_settings).replace(
            token=token, extra_hosts=("testserver",)
        )
        bridge = TelegramBridge(transport, cfg, clock=clock)
        app = create_app(cfg, bridge=bridge)
        client = TestClient(app, base_url="http://testserver")
        created.append(client)
        return client, transport

    yield factory
    for client in created:
        client.close()


def auth(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


class TestModels:
    def test_lists_the_configured_model(self, make_client):
        client, _ = make_client()
        with client:
            response = client.get("/v1/models")
        assert response.status_code == 200
        body = response.json()
        assert body["object"] == "list"
        assert body["data"][0]["id"] == "telegram-bot"


class TestCompletions:
    def test_json_completion(self, make_client):
        client, transport = make_client([(0.01, NewMessage(1, "the answer"))])
        with client:
            response = client.post(
                "/v1/chat/completions",
                json={"model": "telegram-bot", "messages": [{"role": "user", "content": "question"}]},
            )
        assert response.status_code == 200
        body = response.json()
        assert body["choices"][0]["message"]["content"] == "the answer"
        assert transport.sent == ["question"]

    def test_streaming_completion(self, make_client):
        client, _ = make_client([(0.01, NewMessage(1, "streamed answer"))])
        with client:
            response = client.post(
                "/v1/chat/completions",
                json={"messages": [{"role": "user", "content": "q"}], "stream": True},
            )
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.text.rstrip().endswith("data: [DONE]")
        assert "streamed answer" in response.text

    def test_unknown_model_is_still_answered(self, make_client):
        client, _ = make_client([(0.01, NewMessage(1, "ok"))])
        with client:
            response = client.post(
                "/v1/chat/completions",
                json={"model": "anything", "messages": [{"role": "user", "content": "q"}]},
            )
        assert response.status_code == 200
        assert response.json()["model"] == "anything"

    def test_missing_user_message_is_400(self, make_client):
        client, _ = make_client()
        with client:
            response = client.post("/v1/chat/completions", json={"messages": [{"role": "assistant", "content": "x"}]})
        assert response.status_code == 400
        assert response.json()["error"]["type"] == "invalid_request_error"

    def test_timeout_is_504(self, make_client):
        client, _ = make_client([])
        with client:
            response = client.post(
                "/v1/chat/completions", json={"messages": [{"role": "user", "content": "q"}]}
            )
        assert response.status_code == 504
        assert response.json()["error"]["code"] == "telegram_timeout"

    def test_transport_failure_is_502(self, make_client):
        client, _ = make_client([], fail_send=RuntimeError("boom"))
        with client:
            response = client.post(
                "/v1/chat/completions", json={"messages": [{"role": "user", "content": "q"}]}
            )
        assert response.status_code == 502
        assert response.json()["error"]["code"] == "telegram_error"


class TestChatEndpoint:
    def test_reply_shape(self, make_client):
        client, _ = make_client([(0.01, NewMessage(1, "hi back"))])
        with client:
            response = client.post("/api/chat", json={"message": "hi"})
        assert response.status_code == 200
        body = response.json()
        assert body["reply"] == "hi back"
        assert body["message_ids"] == [1]
        assert body["elapsed_ms"] >= 0

    def test_empty_message_is_400(self, make_client):
        client, _ = make_client()
        with client:
            response = client.post("/api/chat", json={"message": "  "})
        assert response.status_code == 400


class TestSecurity:
    def test_token_required_when_configured(self, make_client):
        client, _ = make_client([(0.01, NewMessage(1, "x"))], token="s" * 20)
        with client:
            response = client.post("/api/chat", json={"message": "hi"})
        assert response.status_code == 401
        assert "www-authenticate" in {k.lower() for k in response.headers}

    def test_wrong_token_is_401(self, make_client):
        client, _ = make_client([(0.01, NewMessage(1, "x"))], token="s" * 20)
        with client:
            response = client.post("/api/chat", json={"message": "hi"}, headers=auth("nope"))
        assert response.status_code == 401

    def test_correct_token_passes(self, make_client):
        client, _ = make_client([(0.01, NewMessage(1, "fine"))], token="s" * 20)
        with client:
            response = client.post("/api/chat", json={"message": "hi"}, headers=auth("s" * 20))
        assert response.status_code == 200

    def test_health_and_status_stay_public(self, make_client):
        client, _ = make_client([], token="s" * 20)
        with client:
            assert client.get("/healthz").status_code == 200
            assert client.get("/api/status").status_code == 200

    def test_foreign_host_is_refused(self, make_client):
        client, _ = make_client()
        with client:
            response = client.get("/v1/models", headers={"host": "evil.example"})
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "bad_host"

    def test_form_post_is_refused(self, make_client):
        client, _ = make_client()
        with client:
            response = client.post("/api/chat", data={"message": "hi"})
        assert response.status_code == 415

    def test_broken_json_is_400(self, make_client):
        client, _ = make_client()
        with client:
            response = client.post(
                "/api/chat", content=b"{not json", headers={"content-type": "application/json"}
            )
        assert response.status_code == 400
        assert response.json()["error"]["code"] is None or "JSON" in response.json()["error"]["message"]

    def test_oversized_body_is_413(self, make_client):
        client, _ = make_client()
        body = b'{"message":"' + b"x" * 300_000 + b'"}'
        with client:
            response = client.post("/api/chat", content=body, headers={"content-type": "application/json"})
        assert response.status_code == 413

    def test_security_headers_are_present(self, make_client):
        client, _ = make_client()
        with client:
            response = client.get("/healthz")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"


class TestStaticApp:
    def test_index_is_served(self, make_client):
        client, _ = make_client()
        with client:
            response = client.get("/")
        assert response.status_code == 200
        assert "manifest.webmanifest" in response.text
        assert "/app.js" in response.text

    def test_service_worker_headers(self, make_client):
        client, _ = make_client()
        with client:
            response = client.get("/sw.js")
        assert response.status_code == 200
        assert response.headers["service-worker-allowed"] == "/"
        assert "javascript" in response.headers["content-type"]

    def test_manifest_is_served_as_manifest(self, make_client):
        client, _ = make_client()
        with client:
            response = client.get("/manifest.webmanifest")
        assert response.status_code == 200
        assert json.loads(response.text)["display"] == "standalone"

    def test_status_reports_demo_and_auth(self, make_client):
        client, _ = make_client(settings=Settings(demo=True, extra_hosts=("testserver",)))
        with client:
            body = client.get("/api/status").json()
        assert body["demo"] is True
        assert body["auth_required"] is False
