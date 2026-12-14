import json
from fastapi.testclient import TestClient
import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.stt.base import STTProvider, TranscribeResult
from app.stt.deepgram_provider import DeepgramSTTProvider


class FakeSTTProvider(STTProvider):
    def __init__(self, name: str, result_text: str):
        self.name = name
        self.result_text = result_text
        self.calls = []

    async def transcribe_bytes(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscribeResult:
        self.calls.append(
            {
                "audio_bytes": audio_bytes,
                "filename": filename,
                "language": language,
                "prompt": prompt,
            }
        )
        return TranscribeResult(text=self.result_text, language=language or "multi")

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        return TranscribeResult(text=self.result_text, language=language or "multi")


@pytest.fixture
def app_with_fakes():
    dg = FakeSTTProvider("deepgram", "надо обновить докер на хоумсервер")
    groq = FakeSTTProvider("groq", "hello from groq")
    settings = Settings(api_token="tok", deepgram_api_key="dg-key", groq_api_key="g-key", llm_api_key="")
    app = create_app(settings=settings, deepgram_provider=dg, groq_provider=groq)
    return TestClient(app), dg, groq


def test_transcribe_empty_audio_returns_400(app_with_fakes):
    client, _, _ = app_with_fakes
    resp = client.post(
        "/v1/transcribe",
        headers={"Authorization": "Bearer tok"},
        files={"file": ("empty.wav", b"", "audio/wav")},
    )
    assert resp.status_code == 400


def test_transcribe_deepgram_applies_dictionary_and_snippets(app_with_fakes):
    client, dg, _ = app_with_fakes
    resp = client.post(
        "/v1/transcribe",
        headers={"Authorization": "Bearer tok"},
        files={"file": ("voice.ogg", b"OggS-fake-audio", "audio/ogg")},
        data={
            "provider": "deepgram",
            "profile": "raw",
            "language": "multi",
            "prompt": "Docker, my-server",
            "dictionary": json.dumps({"докер": "Docker"}),
            "snippets": json.dumps({"хоумсервер": "10.0.0.1"}),
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["raw_text"] == "надо обновить докер на хоумсервер"
    assert body["text"] == "надо обновить Docker на 10.0.0.1"
    assert body["provider"] == "deepgram"
    assert body["profile"] == "raw"
    assert len(dg.calls) == 1
    assert dg.calls[0]["filename"] == "voice.ogg"


def test_transcribe_groq_provider(app_with_fakes):
    client, _, groq = app_with_fakes
    resp = client.post(
        "/v1/transcribe",
        headers={"Authorization": "Bearer tok"},
        files={"file": ("clip.wav", b"RIFF0000WAVE", "audio/wav")},
        data={"provider": "groq", "profile": "raw", "language": "en"},
    )
    assert resp.status_code == 200
    assert resp.json()["text"] == "hello from groq"
    assert resp.json()["provider"] == "groq"
    assert len(groq.calls) == 1


@pytest.mark.asyncio
async def test_deepgram_http_provider_parses_response():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"] = request.headers.get("Authorization")
        seen["content_type"] = request.headers.get("Content-Type")
        seen["params"] = dict(request.url.params)
        return httpx.Response(
            200,
            json={
                "results": {
                    "channels": [
                        {"alternatives": [{"transcript": "Привет Deepgram!"}]}
                    ]
                }
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = DeepgramSTTProvider(api_key="dg-secret", model="nova-3", http_client=client)
    res = await provider.transcribe_bytes(b"OggS", filename="voice.ogg", language="multi")
    assert res.text == "Привет Deepgram!"
    assert seen["auth"] == "Token dg-secret"
    assert seen["content_type"] == "audio/ogg"
    assert seen["params"]["model"] == "nova-3"
    assert seen["params"]["language"] == "multi"
    await client.aclose()
