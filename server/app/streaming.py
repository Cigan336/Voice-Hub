import inspect
from typing import Awaitable, Callable
import numpy as np

from app.postprocess.deterministic import apply_deterministic_cleanup
from app.postprocess.llm import LLMPostProcessor
from app.stt.base import STTProvider


EmitCallback = Callable[[dict], Awaitable[None] | None]


def _pcm16_rms(pcm_bytes: bytes) -> float:
    if not pcm_bytes:
        return 0.0
    samples = np.frombuffer(pcm_bytes, dtype=np.int16)
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples.astype(np.float32) ** 2)))


class GroqSegmentStreamer:
    """Segments PCM16 stream by silence pauses / max window and dispatches to Groq STT."""

    def __init__(
        self,
        stt_provider: STTProvider,
        llm_processor: LLMPostProcessor,
        profile: str = "raw",
        language: str | None = None,
        prompt: str | None = None,
        dictionary: dict[str, str] | None = None,
        snippets: dict[str, str] | None = None,
        emit: EmitCallback | None = None,
        sample_rate: int = 16000,
        silence_pause_sec: float = 1.0,
        silence_rms_threshold: float = 280.0,
        max_segment_sec: float = 8.0,
    ) -> None:
        self.stt_provider = stt_provider
        self.llm_processor = llm_processor
        self.profile = profile
        self.language = language
        self.prompt = prompt
        self.dictionary = dictionary or {}
        self.snippets = snippets or {}
        self._emit_cb = emit
        self.sample_rate = sample_rate
        self.silence_pause_sec = silence_pause_sec
        self.silence_rms_threshold = silence_rms_threshold
        self.max_segment_sec = max_segment_sec

        self._buffer = bytearray()
        self._has_speech = False
        self._trailing_silence_sec = 0.0
        self._completed_segments: list[str] = []

    async def _emit(self, payload: dict) -> None:
        if self._emit_cb is None:
            return
        res = self._emit_cb(payload)
        if inspect.isawaitable(res):
            await res

    def _reset_segment(self) -> None:
        self._buffer.clear()
        self._has_speech = False
        self._trailing_silence_sec = 0.0

    async def feed_pcm(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        rms = _pcm16_rms(pcm_bytes)
        chunk_sec = len(pcm_bytes) / (2.0 * self.sample_rate)

        if not self._has_speech and rms < self.silence_rms_threshold:
            return

        self._buffer.extend(pcm_bytes)
        if rms >= self.silence_rms_threshold:
            self._has_speech = True
            self._trailing_silence_sec = 0.0
        elif self._has_speech:
            self._trailing_silence_sec += chunk_sec

        buf_sec = len(self._buffer) / (2.0 * self.sample_rate)
        if self._has_speech and (
            self._trailing_silence_sec >= self.silence_pause_sec or buf_sec >= self.max_segment_sec
        ):
            await self._flush_segment()

    async def _flush_segment(self) -> None:
        if not self._buffer or not self._has_speech:
            self._reset_segment()
            return

        pcm = bytes(self._buffer)
        self._reset_segment()

        res = await self.stt_provider.transcribe_pcm16(
            pcm,
            sample_rate=self.sample_rate,
            language=self.language,
            prompt=self.prompt,
        )
        cleaned = apply_deterministic_cleanup(
            res.text,
            dictionary=self.dictionary,
            snippets=self.snippets,
        )
        llm_res = await self.llm_processor.process(cleaned, profile=self.profile)
        final_text = llm_res.text.strip()
        if final_text:
            await self._emit({"type": "commit", "text": final_text})
            self._completed_segments.append(final_text)

    async def finalize(self) -> str:
        await self._flush_segment()
        full_text = " ".join(s for s in self._completed_segments if s).strip()
        await self._emit({"type": "done", "text": full_text})
        return full_text

    async def cancel(self) -> None:
        self._reset_segment()
