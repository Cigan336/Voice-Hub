import json
import struct
from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.postprocess.llm import LLMPostProcessor
from app.stt.base import STTProvider, TranscribeResult
from app.stt.tinyasr_provider import (
    TinyASRRealtimeStreamer,
    TinyASRSTTProvider,
    f32le_bytes_to_float32_array,
    join_tinyasr_words,
    normalize_tinyasr_langs,
    parse_tinyasr_events,
    pcm16_to_float32_array,
)


def test_pcm16_and_f32le_conversion():
    pcm = struct.pack("<3h", 0, 16384, -32768)
    arr = pcm16_to_float32_array(pcm)
    assert len(arr) == 3
    assert arr[0] == pytest.approx(0.0, abs=1e-6)
    assert arr[1] == pytest.approx(0.5, abs=1e-4)
    assert arr[2] == pytest.approx(-1.0, abs=1e-6)

    raw_f32 = struct.pack("<2f", 0.25, -0.75) + b"\x00"  # unaligned tail byte ignored
    f_arr = f32le_bytes_to_float32_array(raw_f32)
    assert len(f_arr) == 2
    assert f_arr[0] == pytest.approx(0.25, abs=1e-6)
    assert f_arr[1] == pytest.approx(-0.75, abs=1e-6)


def test_normalize_tinyasr_langs():
    assert normalize_tinyasr_langs("multi", ["en", "ru", "uk"]) == ("en,ru", "ru")
    assert normalize_tinyasr_langs("ru", ["en", "ru", "uk"]) == ("ru", "ru")
    assert normalize_tinyasr_langs("en", ["en", "ru", "uk"]) == ("en", "en")
    assert normalize_tinyasr_langs("de", ["en", "ru", "uk"]) == ("ru", "ru")
    assert normalize_tinyasr_langs("uk,ru", ["en", "ru", "uk"]) == ("uk,ru", "uk")


def test_parse_tinyasr_events_and_join_words():
    raw = json.dumps(
        [
            {"type": "partial", "open": [{"text": "Привет"}], "tail": [{"text": "мир"}, {"text": "!"}]},
            {"type": "commit", "words": [{"text": "Привет,"}, {"text": "докер"}, {"text": "!"}]},
        ]
    )
    events = parse_tinyasr_events(raw)
    assert len(events) == 2
    assert join_tinyasr_words(events[0]["open"] + events[0]["tail"]) == "Привет мир!"
    assert join_tinyasr_words(events[1]["words"]) == "Привет, докер!"
    assert parse_tinyasr_events("not-json") == []


class FakeTinyASRProvider(STTProvider):
    is_configured = True
    supported_langs = ["en", "ru", "uk"]

    def __init__(self, text: str = "это кибернетес и докер") -> None:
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


def test_health_models_and_transcribe_with_tinyasr_provider():
    fake_ta = FakeTinyASRProvider("мой кибернетес на хоумсервер")
    settings = Settings(api_token="ta-tok", deepgram_api_key="", groq_api_key="", llm_api_key="")
    app = create_app(settings=settings, tinyasr_provider=fake_ta)
    client = TestClient(app)

    health = client.get("/health").json()
    assert health["tinyasr_configured"] is True

    models = client.get("/v1/models", headers={"Authorization": "Bearer ta-tok"}).json()
    assert "tinyasr" in models["providers"]
    assert models["providers"]["tinyasr"]["model"] == "en-ru-uk"

    resp = client.post(
        "/v1/transcribe",
        headers={"Authorization": "Bearer ta-tok"},
        files={"file": ("voice.ogg", b"OggS-test-payload", "audio/ogg")},
        data={
            "provider": "tinyasr",
            "profile": "raw",
            "language": "ru",
            "dictionary": json.dumps({"кибернетес": "Kubernetes"}),
            "snippets": json.dumps({"хоумсервер": "10.0.0.1"}),
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["provider"] == "tinyasr"
    assert body["raw_text"] == "мой кибернетес на хоумсервер"
    assert body["text"] == "мой Kubernetes на 10.0.0.1"
    assert fake_ta.calls[0]["filename"] == "voice.ogg"


@pytest.mark.asyncio
async def test_tinyasr_realtime_streamer_emits_partial_commit_done():
    class ScriptedSessionProvider(TinyASRSTTProvider):
        def __init__(self) -> None:
            self.lib_path = ""
            self.model_path = ""
            self.vad_path = ""
            self.threads = 1
            self.beam = 4
            self.default_language = "ru"
            self._lib = None
            self._models = 1
            self.supported_langs = ["en", "ru", "uk"]
            self.version = 6
            self.is_configured = True
            self.load_error = None
            self.freed = False

        def create_session(self, language: str | None = None) -> int:
            return 42

        def push_session(self, session: int, samples) -> list[dict]:
            return [
                {"type": "partial", "open": [{"text": "привет"}], "tail": [{"text": "докер"}]},
                {"type": "commit", "words": [{"text": "Привет,"}, {"text": "докер."}]},
            ]

        def finish_session(self, session: int) -> list[dict]:
            return [{"type": "commit", "words": [{"text": "Готово!"}]}]

        def free_session(self, session: int | None) -> None:
            self.freed = True

    provider = ScriptedSessionProvider()
    events: list[dict] = []
    streamer = TinyASRRealtimeStreamer(
        provider=provider,
        llm_processor=LLMPostProcessor(base_url="https://fake", api_key="", model="m"),
        profile="raw",
        language="ru",
        dictionary={"докер": "Docker"},
        emit=events.append,
    )

    await streamer.start()
    await streamer.feed_pcm(struct.pack("<4h", 100, -100, 200, -200))
    full = await streamer.finalize()

    assert events == [
        {"type": "partial", "text": "привет Docker"},
        {"type": "commit", "text": "Привет, Docker."},
        {"type": "commit", "text": "Готово!"},
        {"type": "done", "text": "Привет, Docker. Готово!"},
    ]
    assert full == "Привет, Docker. Готово!"
    assert provider.freed is True


def test_ws_stream_end_to_end_with_tinyasr_factory():
    class FakeTAStreamer:
        def __init__(self, emit, **_kwargs):
            self.emit = emit

        async def start(self):
            pass

        async def feed_pcm(self, pcm: bytes):
            await self.emit({"type": "partial", "text": "тест"})

        async def finalize(self):
            await self.emit({"type": "commit", "text": "Тест!"})
            await self.emit({"type": "done", "text": "Тест!"})
            return "Тест!"

        async def cancel(self):
            pass

    settings = Settings(api_token="ws-ta", deepgram_api_key="", groq_api_key="", llm_api_key="")
    app = create_app(
        settings=settings,
        tinyasr_streamer_factory=lambda **kw: FakeTAStreamer(**kw),
    )
    client = TestClient(app)

    with client.websocket_connect("/v1/stream", headers={"Authorization": "Bearer ws-ta"}) as ws:
        ws.send_json({"type": "start", "provider": "tinyasr", "profile": "raw", "language": "ru"})
        ws.send_bytes(struct.pack("<4h", 10, 20, 30, 40))
        ws.send_json({"type": "stop"})

        received = []
        while True:
            msg = ws.receive_json()
            received.append(msg)
            if msg["type"] in ("done", "error"):
                break

    assert [m["type"] for m in received] == ["partial", "commit", "done"]
    assert received[-1]["text"] == "Тест!"
