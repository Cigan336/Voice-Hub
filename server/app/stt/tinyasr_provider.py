from array import array
import asyncio
import ctypes
import inspect
import json
import logging
from pathlib import Path
import re
import sys
import tempfile
from typing import Awaitable, Callable

from app.postprocess.deterministic import apply_deterministic_cleanup
from app.postprocess.llm import LLMPostProcessor
from app.postprocess.phonetic import parse_glossary
from app.stt.base import STTProvider, TranscribeResult


logger = logging.getLogger(__name__)
EmitCallback = Callable[[dict], Awaitable[None] | None]

_OPENING_PUNCT = frozenset(".,!?;:)]}%»…")


def pcm16_to_float32_array(pcm_bytes: bytes) -> array:
    """Convert little-endian 16-bit signed PCM bytes to a float32 array in [-1.0, 1.0]."""
    aligned = len(pcm_bytes) - (len(pcm_bytes) % 2)
    if aligned <= 0:
        return array("f")
    samples_i16 = array("h")
    samples_i16.frombytes(memoryview(pcm_bytes)[:aligned])
    if sys.byteorder != "little":
        samples_i16.byteswap()
    scale = 1.0 / 32768.0
    return array("f", (s * scale for s in samples_i16))


def f32le_bytes_to_float32_array(raw: bytes) -> array:
    """Convert raw little-endian 32-bit float bytes into an array('f')."""
    aligned = len(raw) - (len(raw) % 4)
    out = array("f")
    if aligned <= 0:
        return out
    out.frombytes(memoryview(raw)[:aligned])
    if sys.byteorder != "little":
        out.byteswap()
    return out


def normalize_tinyasr_langs(
    language: str | None,
    supported_langs: list[str] | None = None,
) -> tuple[str, str]:
    """Map Voice Hub language setting to tinyasr (langs, start_lang) pair."""
    raw = (language or "").strip().lower()
    if not raw or raw in ("multi", "auto"):
        candidates = ["en", "ru"]
        preferred_start = "ru"
    else:
        candidates = [part.strip() for part in raw.split(",") if part.strip()]
        preferred_start = candidates[0] if candidates else "ru"

    if supported_langs:
        supported_map = {code.lower(): code for code in supported_langs if code}
        filtered = [supported_map[c] for c in candidates if c in supported_map]
        if not filtered:
            fallback = supported_map.get("ru") or next(iter(supported_map.values()))
            return fallback, fallback
        start = supported_map.get(preferred_start, filtered[0])
        if start not in filtered:
            start = filtered[0]
        return ",".join(filtered), start

    deduped = list(dict.fromkeys(candidates)) or ["ru"]
    start = preferred_start if preferred_start in deduped else deduped[0]
    return ",".join(deduped), start


def join_tinyasr_words(words: list[dict] | None) -> str:
    """Join tinyasr word objects into clean text without stray punctuation spaces."""
    if not words:
        return ""
    tokens: list[str] = []
    for item in words:
        if isinstance(item, dict):
            tok = str(item.get("text", "")).strip()
        else:
            tok = str(item).strip()
        if not tok:
            continue
        if tokens and len(tok) == 1 and tok in _OPENING_PUNCT:
            tokens[-1] = tokens[-1] + tok
        else:
            tokens.append(tok)
    return " ".join(tokens).strip()


def parse_tinyasr_events(raw_json: str | None) -> list[dict]:
    """Safely parse UTF-8 JSON event arrays returned by tinyasr C API."""
    if not raw_json:
        return []
    try:
        parsed = json.loads(raw_json)
    except (json.JSONDecodeError, TypeError):
        return []
    if isinstance(parsed, list):
        return [item for item in parsed if isinstance(item, dict)]
    if isinstance(parsed, dict):
        return [parsed]
    return []


class TinyASRLibrary:
    """Thin ctypes wrapper matching dkaraush/tinyasr include/tinyasr.h."""

    def __init__(self, lib_path: str | Path) -> None:
        self.lib = ctypes.CDLL(str(lib_path))
        self._bind()

    def _bind(self) -> None:
        lib = self.lib
        lib.tinyasr_version.argtypes = []
        lib.tinyasr_version.restype = ctypes.c_uint32

        lib.tinyasr_load.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_size_t,
        ]
        lib.tinyasr_load.restype = ctypes.c_void_p

        lib.tinyasr_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_free.restype = None

        lib.tinyasr_chunk_ms.argtypes = [ctypes.c_void_p]
        lib.tinyasr_chunk_ms.restype = ctypes.c_uint32

        lib.tinyasr_lang_count.argtypes = [ctypes.c_void_p]
        lib.tinyasr_lang_count.restype = ctypes.c_uint32

        lib.tinyasr_lang.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_lang.restype = ctypes.c_char_p

        lib.tinyasr_set_threads.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        lib.tinyasr_set_threads.restype = None

        lib.tinyasr_session_new.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_char_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        lib.tinyasr_session_new.restype = ctypes.c_void_p

        lib.tinyasr_session_push.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_size_t,
        ]
        lib.tinyasr_session_push.restype = ctypes.c_char_p

        lib.tinyasr_session_finish.argtypes = [ctypes.c_void_p]
        lib.tinyasr_session_finish.restype = ctypes.c_char_p

        lib.tinyasr_session_lang.argtypes = [ctypes.c_void_p]
        lib.tinyasr_session_lang.restype = ctypes.c_char_p

        lib.tinyasr_session_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_session_free.restype = None

        lib.tinyasr_file_new.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_float),
            ctypes.c_size_t,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        lib.tinyasr_file_new.restype = ctypes.c_void_p

        lib.tinyasr_file_lang.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_lang.restype = ctypes.c_char_p

        lib.tinyasr_file_next.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_next.restype = ctypes.c_char_p

        lib.tinyasr_file_free.argtypes = [ctypes.c_void_p]
        lib.tinyasr_file_free.restype = None


_SAFE_EXT_RE = re.compile(r"^\.[a-z0-9]{1,8}$")


async def decode_audio_to_f32le(
    audio_bytes: bytes,
    timeout_sec: float = 30.0,
    filename: str = "audio.bin",
) -> bytes:
    """Decode any audio/video container (OGG/MP3/MP4/WAV/FLAC) into 16kHz mono f32le PCM."""
    raw_ext = Path(filename).suffix.lower()
    suffix = raw_ext if _SAFE_EXT_RE.match(raw_ext) else ".bin"

    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(prefix="voicehub_", suffix=suffix, delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name

        proc = await asyncio.create_subprocess_exec(
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            tmp_path,
            "-vn",
            "-f",
            "f32le",
            "-acodec",
            "pcm_f32le",
            "-ac",
            "1",
            "-ar",
            "16000",
            "pipe:1",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except asyncio.TimeoutError as exc:
            proc.kill()
            await proc.wait()
            raise RuntimeError("ffmpeg decode timed out") from exc

        if proc.returncode != 0:
            err_text = stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ffmpeg decode failed: {err_text or f'exit {proc.returncode}'}")
        return stdout
    finally:
        if tmp_path is not None:
            Path(tmp_path).unlink(missing_ok=True)


def _float_ptr(samples: array):
    """Return a zero-copy ctypes float pointer backed by array('f')."""
    if not samples:
        return None
    buf = (ctypes.c_float * len(samples)).from_buffer(samples)
    return buf


class TinyASRSTTProvider(STTProvider):
    """Local CPU Zipformer2 STT provider backed by Telegram's dkaraush/tinyasr C API."""

    def __init__(
        self,
        lib_path: str = "/opt/tinyasr/libtinyasr.so",
        model_path: str = "/opt/tinyasr/models/en-ru-uk.tzf",
        vad_path: str = "/opt/tinyasr/models/silero_vad.onnx",
        threads: int = 2,
        beam: int = 4,
        default_language: str = "ru",
    ) -> None:
        self.lib_path = lib_path
        self.model_path = model_path
        self.vad_path = vad_path
        self.threads = max(1, int(threads))
        self.beam = max(1, int(beam))
        self.default_language = default_language

        self._lib: TinyASRLibrary | None = None
        self._models: int | None = None
        self.supported_langs: list[str] = []
        self.version: int = 0
        self.is_configured: bool = False
        self.load_error: str | None = None

        self._try_load()

    def _try_load(self) -> None:
        lib_file = Path(self.lib_path)
        model_file = Path(self.model_path)
        vad_file = Path(self.vad_path)
        if not (lib_file.exists() and model_file.exists() and vad_file.exists()):
            self.load_error = "tinyasr library or model files not found"
            return

        try:
            wrapper = TinyASRLibrary(lib_file)
            asr_bytes = model_file.read_bytes()
            vad_bytes = vad_file.read_bytes()
            asr_buf = ctypes.create_string_buffer(asr_bytes)
            vad_buf = ctypes.create_string_buffer(vad_bytes)
            err_buf = ctypes.create_string_buffer(512)
            models = wrapper.lib.tinyasr_load(
                asr_buf,
                len(asr_bytes),
                vad_buf,
                len(vad_bytes),
                err_buf,
                len(err_buf),
            )
            if not models:
                msg = err_buf.value.decode("utf-8", errors="replace").strip() or "tinyasr_load returned NULL"
                self.load_error = msg
                logger.warning("Failed to load tinyasr models: %s", msg)
                return

            wrapper.lib.tinyasr_set_threads(models, self.threads)
            lang_count = wrapper.lib.tinyasr_lang_count(models)
            langs: list[str] = []
            for idx in range(lang_count):
                raw_lang = wrapper.lib.tinyasr_lang(models, idx)
                if raw_lang:
                    langs.append(raw_lang.decode("utf-8", errors="replace"))

            self._lib = wrapper
            self._models = models
            self.supported_langs = langs
            self.version = int(wrapper.lib.tinyasr_version())
            self.is_configured = True
            self.load_error = None
            logger.info(
                "Loaded tinyasr v%s (langs=%s, threads=%s)",
                self.version,
                langs,
                self.threads,
            )
        except Exception as exc:
            self.load_error = str(exc)
            logger.warning("tinyasr initialization skipped: %s", exc)

    def close(self) -> None:
        if self._lib is not None and self._models:
            self._lib.lib.tinyasr_free(self._models)
            self._models = None
            self.is_configured = False

    def _run_file_pass(self, samples: array, language: str | None) -> TranscribeResult:
        if not self.is_configured or self._lib is None or not self._models:
            raise RuntimeError(self.load_error or "tinyasr is not configured on the server")
        if not samples:
            return TranscribeResult(text="", language=language or self.default_language)

        langs, _ = normalize_tinyasr_langs(language or self.default_language, self.supported_langs)
        buf = _float_ptr(samples)
        handle = self._lib.lib.tinyasr_file_new(
            self._models,
            buf,
            len(samples),
            langs.encode("utf-8"),
            self.beam,
        )
        if not handle:
            raise RuntimeError("tinyasr_file_new failed")

        try:
            words: list[dict] = []
            while True:
                raw_chunk = self._lib.lib.tinyasr_file_next(handle)
                if raw_chunk is None:
                    break
                events = parse_tinyasr_events(raw_chunk.decode("utf-8", errors="replace"))
                words.extend(events)

            lang_ptr = self._lib.lib.tinyasr_file_lang(handle)
            detected = lang_ptr.decode("utf-8", errors="replace") if lang_ptr else langs.split(",")[0]
            return TranscribeResult(text=join_tinyasr_words(words), language=detected)
        finally:
            self._lib.lib.tinyasr_file_free(handle)

    async def transcribe_bytes(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscribeResult:
        if not self.is_configured:
            raise RuntimeError(self.load_error or "tinyasr is not configured on the server")
        raw_f32 = await decode_audio_to_f32le(audio_bytes, filename=filename)
        samples = f32le_bytes_to_float32_array(raw_f32)
        return await asyncio.to_thread(self._run_file_pass, samples, language)

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        if not self.is_configured:
            raise RuntimeError(self.load_error or "tinyasr is not configured on the server")
        if sample_rate != 16000:
            raise RuntimeError("tinyasr PCM16 expects 16000 Hz mono audio")
        samples = pcm16_to_float32_array(pcm_bytes)
        return await asyncio.to_thread(self._run_file_pass, samples, language)

    def create_session(self, language: str | None = None) -> int:
        if not self.is_configured or self._lib is None or not self._models:
            raise RuntimeError(self.load_error or "tinyasr is not configured on the server")
        langs, start_lang = normalize_tinyasr_langs(language or self.default_language, self.supported_langs)
        session = self._lib.lib.tinyasr_session_new(
            self._models,
            langs.encode("utf-8"),
            start_lang.encode("utf-8"),
            None,
            self.beam,
        )
        if not session:
            raise RuntimeError("tinyasr_session_new failed")
        return session

    def push_session(self, session: int, samples: array) -> list[dict]:
        if not samples or self._lib is None or not session:
            return []
        buf = _float_ptr(samples)
        raw = self._lib.lib.tinyasr_session_push(session, buf, len(samples))
        if not raw:
            return []
        return parse_tinyasr_events(raw.decode("utf-8", errors="replace"))

    def finish_session(self, session: int) -> list[dict]:
        if self._lib is None or not session:
            return []
        raw = self._lib.lib.tinyasr_session_finish(session)
        if not raw:
            return []
        return parse_tinyasr_events(raw.decode("utf-8", errors="replace"))

    def free_session(self, session: int | None) -> None:
        if self._lib is not None and session:
            self._lib.lib.tinyasr_session_free(session)


class TinyASRRealtimeStreamer:
    """Real-time WebSocket streamer mirroring DeepgramRealtimeStreamer events."""

    def __init__(
        self,
        provider: TinyASRSTTProvider,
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
        self._glossary = parse_glossary(prompt, self.dictionary) if (prompt or self.dictionary) else None
        self._emit_cb = emit
        self.sample_rate = sample_rate

        self._session: int | None = None
        self._lock = asyncio.Lock()
        self._committed_sentences: list[str] = []
        self._last_partial: str = ""

    async def _emit(self, payload: dict) -> None:
        if self._emit_cb is None:
            return
        res = self._emit_cb(payload)
        if inspect.isawaitable(res):
            await res

    async def start(self) -> None:
        async with self._lock:
            self._session = await asyncio.to_thread(self.provider.create_session, self.language)

    async def _handle_events(self, events: list[dict]) -> None:
        for ev in events:
            ev_type = ev.get("type")
            if ev_type == "partial":
                words = list(ev.get("open") or []) + list(ev.get("tail") or [])
                raw_text = join_tinyasr_words(words)
                if not raw_text:
                    continue
                cleaned = apply_deterministic_cleanup(
                    raw_text,
                    dictionary=self.dictionary,
                    snippets=self.snippets,
                    glossary=self._glossary,
                )
                if cleaned and cleaned != self._last_partial:
                    self._last_partial = cleaned
                    await self._emit({"type": "partial", "text": cleaned})
            elif ev_type == "commit":
                raw_text = join_tinyasr_words(ev.get("words"))
                if not raw_text:
                    continue
                cleaned = apply_deterministic_cleanup(
                    raw_text,
                    dictionary=self.dictionary,
                    snippets=self.snippets,
                    glossary=self._glossary,
                )
                if not cleaned:
                    continue
                self._last_partial = ""
                await self._emit({"type": "commit", "text": cleaned})
                final_sent = cleaned
                if self.profile != "raw" and self.llm_processor.is_configured:
                    llm_res = await self.llm_processor.process(cleaned, profile=self.profile)
                    candidate = llm_res.text.strip() or cleaned
                    if candidate != cleaned:
                        await self._emit(
                            {
                                "type": "replace",
                                "replace_chars": len(cleaned),
                                "text": candidate,
                            }
                        )
                        final_sent = candidate
                self._committed_sentences.append(final_sent)

    async def feed_pcm(self, pcm_bytes: bytes) -> None:
        if not pcm_bytes:
            return
        samples = pcm16_to_float32_array(pcm_bytes)
        if not samples:
            return
        async with self._lock:
            if not self._session:
                return
            events = await asyncio.to_thread(self.provider.push_session, self._session, samples)
        if events:
            await self._handle_events(events)

    async def finalize(self) -> str:
        events: list[dict] = []
        async with self._lock:
            session = self._session
            self._session = None
            if session:
                try:
                    events = await asyncio.to_thread(self.provider.finish_session, session)
                finally:
                    await asyncio.to_thread(self.provider.free_session, session)

        if events:
            await self._handle_events(events)
        full_text = " ".join(s for s in self._committed_sentences if s).strip()
        await self._emit({"type": "done", "text": full_text})
        return full_text

    async def cancel(self) -> None:
        async with self._lock:
            session = self._session
            self._session = None
            if session:
                await asyncio.to_thread(self.provider.free_session, session)
