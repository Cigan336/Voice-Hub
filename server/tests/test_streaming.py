import struct
from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.postprocess.llm import LLMPostProcessor, LLMResult
from app.streaming import GroqSegmentStreamer
from app.stt.base import STTProvider, TranscribeResult
from app.stt.deepgram_provider import DeepgramRealtimeStreamer, DeepgramSTTProvider


def make_pcm_chunk(amplitude: int, samples: int = 3200) -> bytes:
    return struct.pack(f"<{samples}h", *([amplitude] * samples))


class ScriptedSTTProvider(STTProvider):
    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.pcm_calls = 0

    async def transcribe_bytes(self, audio_bytes, filename="audio.wav", language=None, prompt=None):
        return TranscribeResult(text=self.responses[-1] if self.responses else "", language=language or "ru")

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        self.pcm_calls += 1
        idx = min(self.pcm_calls - 1, len(self.responses) - 1)
        return TranscribeResult(text=self.responses[idx], language=language or "ru")


class FakeLLM(LLMPostProcessor):
    def __init__(self, replacement: str | None = None):
        super().__init__(base_url="https://fake", api_key="key", model="m")
        self.replacement = replacement

    async def process(self, text: str, profile: str = "raw") -> LLMResult:
        if profile == "raw" or self.replacement is None:
            return LLMResult(text=text, llm_fallback=False)
        return LLMResult(text=self.replacement, llm_fallback=False)


@pytest.mark.asyncio
async def test_deepgram_realtime_streamer_partial_commit_and_llm_replace():
    dg = DeepgramSTTProvider(api_key="dg-key")
    events = []
    streamer = DeepgramRealtimeStreamer(
        provider=dg,
        llm_processor=FakeLLM(replacement="Привет, Docker!"),
        profile="chat",
        dictionary={"докер": "Docker"},
        emit=events.append,
    )

    await streamer.handle_dg_message(
        {
            "type": "Results",
            "is_final": False,
            "speech_final": False,
            "channel": {"alternatives": [{"transcript": "привет"}]},
        }
    )
    await streamer.handle_dg_message(
        {
            "type": "Results",
            "is_final": True,
            "speech_final": True,
            "channel": {"alternatives": [{"transcript": "привет докер"}]},
        }
    )
    full = await streamer.finalize()

    assert events[0] == {"type": "partial", "text": "привет"}
    assert events[1] == {"type": "commit", "text": "привет Docker"}
    assert events[2] == {
        "type": "replace",
        "replace_chars": len("привет Docker"),
        "text": "Привет, Docker!",
    }
    assert events[3] == {"type": "done", "text": "Привет, Docker!"}
    assert full == "Привет, Docker!"


@pytest.mark.asyncio
async def test_groq_streaming_segments_on_silence():
    stt = ScriptedSTTProvider(["первая фраза"])
    events = []
    streamer = GroqSegmentStreamer(
        stt_provider=stt,
        llm_processor=FakeLLM(),
        profile="raw",
        emit=events.append,
        silence_pause_sec=0.4,
    )

    await streamer.feed_pcm(make_pcm_chunk(2500, samples=3200))
    await streamer.feed_pcm(make_pcm_chunk(0, samples=4000))
    await streamer.feed_pcm(make_pcm_chunk(0, samples=4000))
    await streamer.finalize()

    commits = [e["text"] for e in events if e["type"] == "commit"]
    assert commits == ["первая фраза"]
    assert events[-1] == {"type": "done", "text": "первая фраза"}


def test_ws_stream_end_to_end_with_fake_deepgram_streamer():
    class FakeDGStreamer:
        def __init__(self, emit, **_kwargs):
            self.emit = emit
            self.bytes_received = 0

        async def start(self):
            pass

        async def feed_pcm(self, pcm: bytes):
            self.bytes_received += len(pcm)
            await self.emit({"type": "partial", "text": "привет"})

        async def finalize(self):
            await self.emit({"type": "commit", "text": "Привет!"})
            await self.emit({"type": "done", "text": "Привет!"})
            return "Привет!"

        async def cancel(self):
            pass

    settings = Settings(api_token="ws-tok", deepgram_api_key="dg", groq_api_key="", llm_api_key="")
    app = create_app(
        settings=settings,
        deepgram_streamer_factory=lambda **kw: FakeDGStreamer(**kw),
    )
    client = TestClient(app)

    with client.websocket_connect("/v1/stream", headers={"Authorization": "Bearer ws-tok"}) as ws:
        ws.send_json({"type": "start", "provider": "deepgram", "profile": "raw", "language": "multi"})
        ws.send_bytes(make_pcm_chunk(2500, samples=1600))
        ws.send_json({"type": "stop"})

        received = []
        while True:
            msg = ws.receive_json()
            received.append(msg)
            if msg["type"] in ("done", "error"):
                break

    assert [m["type"] for m in received] == ["partial", "commit", "done"]
    assert received[-1]["text"] == "Привет!"
