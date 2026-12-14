import json
import struct
import threading
from types import SimpleNamespace
from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.postprocess.llm import LLMPostProcessor
from app.stt.base import STTProvider, TranscribeResult
from app.stt.gigaam_provider import GigaAMRealtimeStreamer, GigaAMSTTProvider


class FakeGigaAMProvider(STTProvider):
    is_configured = True
    supports_streaming = True

    def __init__(self, text: str = "Деплою Claude Code и Docker на prod") -> None:
        self.text = text
        self.calls: list[dict] = []

    async def transcribe_bytes(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscribeResult:
        self.calls.append({"filename": filename, "language": language, "size": len(audio_bytes)})
        return TranscribeResult(text=self.text, language=language or "ru")

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        return TranscribeResult(text=self.text, language=language or "ru")


def test_health_models_and_transcribe_with_gigaam_provider():
    fake_gg = FakeGigaAMProvider("запустил хоумсервер через Claude Code")
    settings = Settings(api_token="gg-tok", deepgram_api_key="", groq_api_key="", llm_api_key="")
    app = create_app(settings=settings, gigaam_provider=fake_gg)
    client = TestClient(app)

    health = client.get("/health").json()
    assert health["gigaam_configured"] is True

    models = client.get("/v1/models", headers={"Authorization": "Bearer gg-tok"}).json()
    assert "gigaam" in models["providers"]
    assert models["providers"]["gigaam"]["model"] == "GigaAM-Dev-Q8_0"

    resp = client.post(
        "/v1/transcribe",
        headers={"Authorization": "Bearer gg-tok"},
        files={"file": ("voice.ogg", b"OggS-test", "audio/ogg")},
        data={
            "provider": "gigaam",
            "profile": "raw",
            "language": "ru",
            "snippets": json.dumps({"хоумсервер": "10.0.0.1"}),
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "gigaam"
    assert body["text"] == "запустил 10.0.0.1 через Claude Code"
    assert fake_gg.calls[0]["filename"] == "voice.ogg"


@pytest.mark.asyncio
async def test_gigaam_realtime_streamer_native_and_buffered_fallback():
    class FakeModelProvider(GigaAMSTTProvider):
        def __init__(self, streaming: bool) -> None:
            self.model_path = ""
            self.lib_path = ""
            self.threads = 2
            self.default_language = "ru"
            self._compute_lock = threading.Lock()
            self._transcribe_cpp = None
            self._model = object()
            self.arch = "gigaam"
            self.variant = "v4-e2e-rnnt"
            self.supports_streaming = streaming
            self.is_configured = True
            self.load_error = None
            self.closed = False

        def open_stream(self, language: str | None = None):
            return "sess", "stream"

        def feed_stream(self, stream, samples):
            return False, True, "", "проверяем"

        def finalize_stream(self, session, stream) -> str:
            self.closed = True
            return "Проверяем Claude Code!"

        def close_stream(self, session, stream) -> None:
            self.closed = True

        async def transcribe_pcm16(self, pcm_bytes, sample_rate=16000, language=None, prompt=None, beam_size=1):
            return TranscribeResult(text="Буферный режим ОК", language="ru")

    # 1. Native streaming path
    events_native: list[dict] = []
    prov_native = FakeModelProvider(streaming=True)
    streamer_native = GigaAMRealtimeStreamer(
        provider=prov_native,
        llm_processor=LLMPostProcessor(base_url="https://fake", api_key="", model="m"),
        profile="raw",
        language="ru",
        emit=events_native.append,
    )
    await streamer_native.start()
    await streamer_native.feed_pcm(struct.pack("<4h", 10, 20, 30, 40))
    done_native = await streamer_native.finalize()
    assert events_native == [
        {"type": "partial", "text": "проверяем"},
        {"type": "commit", "text": "Проверяем Claude Code!"},
        {"type": "done", "text": "Проверяем Claude Code!"},
    ]
    assert done_native == "Проверяем Claude Code!"
    assert prov_native.closed is True

    # 2. Buffered fallback path when supports_streaming=False
    events_buf: list[dict] = []
    prov_buf = FakeModelProvider(streaming=False)
    streamer_buf = GigaAMRealtimeStreamer(
        provider=prov_buf,
        llm_processor=LLMPostProcessor(base_url="https://fake", api_key="", model="m"),
        profile="raw",
        language="ru",
        emit=events_buf.append,
    )
    await streamer_buf.start()
    await streamer_buf.feed_pcm(struct.pack("<4h", 10, 20, 30, 40))
    done_buf = await streamer_buf.finalize()
    assert events_buf == [
        {"type": "commit", "text": "Буферный режим ОК"},
        {"type": "done", "text": "Буферный режим ОК"},
    ]
    assert done_buf == "Буферный режим ОК"


def test_ws_stream_end_to_end_with_gigaam_factory():
    class FakeGGStreamer:
        def __init__(self, emit, **_kwargs):
            self.emit = emit

        async def start(self):
            pass

        async def feed_pcm(self, pcm: bytes):
            await self.emit({"type": "partial", "text": "тест"})

        async def finalize(self):
            await self.emit({"type": "commit", "text": "Тест GigaAM!"})
            await self.emit({"type": "done", "text": "Тест GigaAM!"})
            return "Тест GigaAM!"

        async def cancel(self):
            pass

    settings = Settings(api_token="ws-gg", deepgram_api_key="", groq_api_key="", llm_api_key="")
    app = create_app(
        settings=settings,
        gigaam_streamer_factory=lambda **kw: FakeGGStreamer(**kw),
    )
    client = TestClient(app)

    with client.websocket_connect("/v1/stream", headers={"Authorization": "Bearer ws-gg"}) as ws:
        ws.send_json({"type": "start", "provider": "gigaam", "profile": "raw", "language": "ru"})
        ws.send_bytes(struct.pack("<4h", 10, 20, 30, 40))
        ws.send_json({"type": "stop"})

        received = []
        while True:
            msg = ws.receive_json()
            received.append(msg)
            if msg["type"] in ("done", "error"):
                break

    assert [m["type"] for m in received] == ["partial", "commit", "done"]
    assert received[-1]["text"] == "Тест GigaAM!"
