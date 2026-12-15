from array import array
import asyncio
import importlib
import inspect
import logging
import os
from pathlib import Path
import threading
from typing import Awaitable, Callable

from app.postprocess.deterministic import apply_deterministic_cleanup
from app.postprocess.llm import LLMPostProcessor
from app.stt.base import STTProvider, TranscribeResult
from app.stt.tinyasr_provider import (
    decode_audio_to_f32le,
    f32le_bytes_to_float32_array,
    pcm16_to_float32_array,
)


logger = logging.getLogger(__name__)
EmitCallback = Callable[[dict], Awaitable[None] | None]


def _normalize_gigaam_language(language: str | None) -> str | None:
    raw = (language or "").strip().lower()
    if not raw or raw in ("multi", "auto"):
        return "ru"
    return raw


class GigaAMSTTProvider(STTProvider):
    """Local CPU GigaAM-Dev GGUF provider powered by transcribe.cpp."""

    def __init__(
        self,
        model_path: str = "/opt/models/GigaAM-Dev-Q8_0.gguf",
        lib_path: str = "",
        threads: int = 2,
        default_language: str = "ru",
    ) -> None:
        self.model_path = model_path
        self.lib_path = lib_path
        self.threads = max(1, int(threads))
        self.default_language = default_language

        self._compute_lock = threading.Lock()
        self._transcribe_cpp = None
        self._model = None
        self.arch: str = ""
        self.variant: str = ""
        self.supports_streaming: bool = False
        self.is_configured: bool = False
        self.load_error: str | None = None

        self._try_load()

    def _try_load(self) -> None:
        model_file = Path(self.model_path)
        if not model_file.exists():
            self.load_error = f"GigaAM model file not found: {model_file}"
            return

        if self.lib_path and not os.environ.get("TRANSCRIBE_LIBRARY"):
            os.environ["TRANSCRIBE_LIBRARY"] = self.lib_path

        try:
            mod = importlib.import_module("transcribe_cpp")
            model = mod.Model(str(model_file), backend="cpu")
            caps = getattr(model, "capabilities", None)
            self._transcribe_cpp = mod
            self._model = model
            self.arch = str(getattr(model, "arch", "gigaam"))
            self.variant = str(getattr(model, "variant", ""))
            self.supports_streaming = bool(getattr(caps, "supports_streaming", False))
            self.is_configured = True
            self.load_error = None
            logger.info(
                "Loaded GigaAM-Dev (%s/%s, streaming=%s, threads=%s)",
                self.arch,
                self.variant,
                self.supports_streaming,
                self.threads,
            )
        except Exception as exc:
            self.load_error = str(exc)
            logger.warning("GigaAM initialization skipped: %s", exc)

    def close(self) -> None:
        if self._model is not None:
            close_fn = getattr(self._model, "close", None)
            if callable(close_fn):
                close_fn()
            self._model = None
            self.is_configured = False

    def _run_offline(self, samples: array, language: str | None) -> TranscribeResult:
        if not self.is_configured or self._model is None:
            raise RuntimeError(self.load_error or "GigaAM-Dev is not configured on the server")
        lang = _normalize_gigaam_language(language or self.default_language)
        if not samples:
            return TranscribeResult(text="", language=lang or "ru")

        with self._compute_lock:
            with self._model.session(n_threads=self.threads) as session:
                result = session.run(samples, timestamps="none", language=lang)
        text = str(getattr(result, "text", "") or "").strip()
        detected = str(getattr(result, "language", "") or lang or "ru")
        return TranscribeResult(text=text, language=detected)

    async def transcribe_bytes(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscribeResult:
        if not self.is_configured:
            raise RuntimeError(self.load_error or "GigaAM-Dev is not configured on the server")
        raw_f32 = await decode_audio_to_f32le(audio_bytes, filename=filename)
        samples = f32le_bytes_to_float32_array(raw_f32)
        return await asyncio.to_thread(self._run_offline, samples, language)

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        if not self.is_configured:
            raise RuntimeError(self.load_error or "GigaAM-Dev is not configured on the server")
        if sample_rate != 16000:
            raise RuntimeError("GigaAM PCM16 expects 16000 Hz mono audio")
        samples = pcm16_to_float32_array(pcm_bytes)
        return await asyncio.to_thread(self._run_offline, samples, language)

    def open_stream(self, language: str | None = None):
        if not self.is_configured or self._model is None:
            raise RuntimeError(self.load_error or "GigaAM-Dev is not configured on the server")
        lang = _normalize_gigaam_language(language or self.default_language)
        with self._compute_lock:
            session = self._model.session(n_threads=self.threads)
            stream = session.stream(language=lang)
        return session, stream

    def feed_stream(self, stream, samples: array) -> tuple[bool, bool, str, str]:
        with self._compute_lock:
            update = stream.feed(samples)
            view = stream.text()
        committed = str(getattr(view, "committed", "") or "")
        tentative = str(getattr(view, "tentative", "") or "")
        return (
            bool(getattr(update, "committed_changed", False)),
            bool(getattr(update, "tentative_changed", False)),
            committed,
            tentative,
        )

    def finalize_stream(self, session, stream) -> str:
        try:
            with self._compute_lock:
                stream.finalize()
                view = stream.text()
            committed = str(getattr(view, "committed", "") or "")
            tentative = str(getattr(view, "tentative", "") or "")
            return f"{committed} {tentative}".strip() if (committed and tentative) else (committed or tentative)
        finally:
            self.close_stream(session, stream)

    def close_stream(self, session, stream) -> None:
        with self._compute_lock:
            for obj in (stream, session):
                if obj is None:
                    continue
                close_fn = getattr(obj, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        pass


class GigaAMRealtimeStreamer:
    """Real-time WebSocket streamer for GigaAM-Dev (native stream with offline fallback)."""

    def __init__(
        self,
        provider: GigaAMSTTProvider,
        llm_processor: LLMPostProcessor,
        profile: str = "raw",
        language: str | None = None,
        prompt: str | None = None,
        dictionary: dict[str, str] | None = None,
        snippets: dict[str, str] | None = None,
        emit: EmitCallback | None = None,
        sample_rate: int = 16000,
    ) -> None:
        self.provider = provider
        self.llm_processor = llm_processor
        self.profile = profile
        self.language = language
        self.prompt = prompt
        self.dictionary = dictionary or {}
        self.snippets = snippets or {}
        self._emit_cb = emit
        self.sample_rate = sample_rate

        self._lock = asyncio.Lock()
        self._session = None
        self._stream = None
        self._buffered_pcm = bytearray()
        self._use_native_stream = False
        self._last_committed_raw = ""
        self._last_partial = ""
        self._committed_chunks: list[str] = []

    async def _emit(self, payload: dict) -> None:
        if self._emit_cb is None:
            return
        res = self._emit_cb(payload)
        if inspect.isawaitable(res):
            await res

    def _clean(self, text: str) -> str:
        return apply_deterministic_cleanup(
            text,
            dictionary=self.dictionary,
            snippets=self.snippets,
        )

    async def start(self) -> None:
        if not self.provider.is_configured:
            raise RuntimeError(self.provider.load_error or "GigaAM-Dev is not configured on the server")
        if self.provider.supports_streaming:
            try:
                async with self._lock:
                    self._session, self._stream = await asyncio.to_thread(
                        self.provider.open_stream, self.language
                    )
                    self._use_native_stream = True
                return
            except Exception as exc:
                logger.warning("GigaAM native streaming unavailable, using buffered fallback: %s", exc)
        self._use_native_stream = False

    async def _emit_delta(self, full_committed: str, tentative: str = "") -> None:
        if full_committed and len(full_committed) > len(self._last_committed_raw):
            if full_committed.startswith(self._last_committed_raw):
                delta_raw = full_committed[len(self._last_committed_raw):].strip()
            else:
                delta_raw = full_committed.strip()
            self._last_committed_raw = full_committed
            if delta_raw:
                cleaned = self._clean(delta_raw)
                if cleaned:
                    self._last_partial = ""
                    await self._emit({"type": "commit", "text": cleaned})
                    final_sent = cleaned
                    if self.profile != "raw" and self.llm_processor.is_configured:
                        llm_res = await self.llm_processor.process(cleaned, profile=self.profile)
                        cand = llm_res.text.strip() or cleaned
                        if cand != cleaned:
                            await self._emit(
                                {
                                    "type": "replace",
                                    "replace_chars": len(cleaned),
                                    "text": cand,
                                }
                            )
                            final_sent = cand
                    self._committed_chunks.append(final_sent)

        preview_raw = f"{full_committed} {tentative}".strip() if tentative else ""
        if preview_raw:
            preview = self._clean(preview_raw)
            if preview and preview != self._last_partial:
                self._last_partial = preview
                await self._emit({"type": "partial", "text": preview})

    async def feed_pcm(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        if not self._use_native_stream:
            async with self._lock:
                self._buffered_pcm.extend(pcm_bytes)
            return

        samples = pcm16_to_float32_array(pcm_bytes)
        if not samples:
            return

        async with self._lock:
            if self._stream is None:
                return
            _, _, committed, tentative = await asyncio.to_thread(
                self.provider.feed_stream, self._stream, samples
            )
        await self._emit_delta(committed, tentative)

    async def finalize(self) -> str:
        if not self._use_native_stream:
            async with self._lock:
                raw_pcm = bytes(self._buffered_pcm)
                self._buffered_pcm.clear()
            if raw_pcm:
                res = await self.provider.transcribe_pcm16(
                    raw_pcm,
                    sample_rate=self.sample_rate,
                    language=self.language,
                )
                cleaned = self._clean(res.text)
                if cleaned:
                    if self.profile != "raw" and self.llm_processor.is_configured:
                        llm_res = await self.llm_processor.process(cleaned, profile=self.profile)
                        cleaned = llm_res.text.strip() or cleaned
                    await self._emit({"type": "commit", "text": cleaned})
                    self._committed_chunks.append(cleaned)
            full_text = " ".join(c for c in self._committed_chunks if c).strip()
            await self._emit({"type": "done", "text": full_text})
            return full_text

        final_raw = ""
        async with self._lock:
            session, stream = self._session, self._stream
            self._session = None
            self._stream = None
            if stream is not None:
                final_raw = await asyncio.to_thread(self.provider.finalize_stream, session, stream)

        if final_raw:
            await self._emit_delta(final_raw, "")
        full_text = " ".join(c for c in self._committed_chunks if c).strip()
        await self._emit({"type": "done", "text": full_text})
        return full_text

    async def cancel(self) -> None:
        async with self._lock:
            self._buffered_pcm.clear()
            session, stream = self._session, self._stream
            self._session = None
            self._stream = None
            if stream is not None or session is not None:
                await asyncio.to_thread(self.provider.close_stream, session, stream)
