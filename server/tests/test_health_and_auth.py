from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app


@pytest.fixture
def auth_client():
    settings = Settings(
        api_token="secret-test-token",
        deepgram_api_key="",
        groq_api_key="",
        llm_api_key="",
    )
    app = create_app(settings=settings)
    return TestClient(app)


def test_health_is_public(auth_client: TestClient):
    resp = auth_client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["model"] == "nova-3"
    assert data["deepgram_configured"] is False
    assert data["groq_configured"] is False
    assert data["llm_configured"] is False


def test_models_requires_bearer_token(auth_client: TestClient):
    assert auth_client.get("/v1/models").status_code == 401
    assert auth_client.get("/v1/models", headers={"Authorization": "Bearer wrong"}).status_code == 401

    ok = auth_client.get("/v1/models", headers={"Authorization": "Bearer secret-test-token"})
    assert ok.status_code == 200
    data = ok.json()
    assert set(data["providers"].keys()) == {"deepgram", "groq"}
    assert set(data["profiles"]) >= {"raw", "chat", "clean"}


def test_transcribe_requires_bearer_token(auth_client: TestClient):
    resp = auth_client.post(
        "/v1/transcribe",
        files={"file": ("test.wav", b"RIFF0000WAVE", "audio/wav")},
    )
    assert resp.status_code == 401


def test_ws_stream_rejects_unauthorized(auth_client: TestClient):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with auth_client.websocket_connect("/v1/stream", headers={"Authorization": "Bearer wrong"}):
            pass
    assert exc_info.value.code == 1008
