import asyncio
import inspect
import io
import json
from pathlib import Path
from typing import Awaitable, Callable
from urllib.parse import urlencode
import wave
import httpx
import websockets

from app.postprocess.deterministic import apply_deterministic_cleanup
from app.postprocess.llm import LLMPostProcessor
from app.postprocess.phonetic import parse_glossary
from app.stt.base import STTProvider, TranscribeResult


EmitCallback = Callable[[dict], Awaitable[None] | None]

_MIME_MAP = {
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".mp3": "audio/mpeg",
    ".mp4": "video/mp4",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
    ".flac": "audio/flac",
}


def _parse_keyterms(prompt: str | None) -> list[str]:
    if not prompt:
        return []
    terms = []
    for part in prompt.split(","):
        cleaned = part.strip()
        if cleaned and len(cleaned) <= 40:
            terms.append(cleaned)
        if len(terms) >= 80:
            break
    return terms


class DeepgramSTTProvider(STTProvider):
    LISTEN_HTTP_URL = "https://api.deepgram.com/v1/listen"
    LISTEN_WS_URL = "wss://api.deepgram.com/v1/listen"

    def __init__(
        self,
        api_key: str,
        model: str = "nova-3",
        default_language: str = "multi",
        timeout_sec: float = 20.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.default_language = default_language
        self.timeout_sec = timeout_sec
        self._http_client = http_client

    async def transcribe_bytes(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscribeResult:
        if not self.api_key:
            raise RuntimeError("DEEPGRAM_API_KEY is not configured on the server")

        lang = language or self.default_language or "multi"
        params: list[tuple[str, str]] = [
            ("model", self.model),
            ("language", lang),
            ("smart_format", "true"),
            ("punctuate", "true"),
        ]
        if lang == "multi":
            params.extend([("language_hint", "ru"), ("language_hint", "en")])
        for term in _parse_keyterms(prompt):
            params.append(("keyterm", term))
        ext = Path(filename).suffix.lower()
        content_type = _MIME_MAP.get(ext, "application/octet-stream")
        headers = {
            "Authorization": f"Token {self.api_key}",
            "Content-Type": content_type,
        }

        if self._http_client is not None:
            resp = await self._http_client.post(
                self.LISTEN_HTTP_URL,
                headers=headers,
                params=params,
                content=audio_bytes,
                timeout=self.timeout_sec,
            )
        else:
            async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                resp = await client.post(
                    self.LISTEN_HTTP_URL,
                    headers=headers,
                    params=params,
                    content=audio_bytes,
                )

        resp.raise_for_status()
        payload = resp.json()
        transcript = (
            payload.get("results", {})
            .get("channels", [{}])[0]
            .get("alternatives", [{}])[0]
            .get("transcript", "")
            .strip()
        )
        return TranscribeResult(text=transcript, language=lang)

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        if not pcm_bytes:
            return TranscribeResult(text="", language=language or self.default_language)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes)
        return await self.transcribe_bytes(
            buf.getvalue(),
            filename="stream.wav",
            language=language,
            prompt=prompt,
        )

    def build_ws_url(
        self,
        language: str | None = None,
        sample_rate: int = 16000,
        prompt: str | None = None,
    ) -> str:
        lang = language or self.default_language or "multi"
        params: list[tuple[str, str]] = [
            ("model", self.model),
            ("language", lang),
            ("encoding", "linear16"),
            ("sample_rate", str(sample_rate)),
            ("channels", "1"),
            ("interim_results", "true"),
            ("smart_format", "true"),
            ("punctuate", "true"),
            ("endpointing", "500"),
        ]
        if lang == "multi":
            params.extend([("language_hint", "ru"), ("language_hint", "en")])
        for term in _parse_keyterms(prompt):
            params.append(("keyterm", term))
        return f"{self.LISTEN_WS_URL}?{urlencode(params)}"


class DeepgramRealtimeStreamer:
    def __init__(
        self,
        provider: DeepgramSTTProvider,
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

        self._ws = None
        self._reader_task: asyncio.Task | None = None
        self._sentence_chunks: list[str] = []
        self._sentence_committed = ""
        self._last_interim = ""
        self._completed_sentences: list[str] = []

    async def _emit(self, payload: dict) -> None:
        if self._emit_cb is None:
            return
        res = self._emit_cb(payload)
        if inspect.isawaitable(res):
            await res

    async def start(self) -> None:
        if not self.provider.api_key:
            raise RuntimeError("DEEPGRAM_API_KEY is not configured on the server")
        url = self.provider.build_ws_url(
            language=self.language,
            sample_rate=self.sample_rate,
            prompt=self.prompt,
        )
        self._ws = await websockets.connect(
            url,
            additional_headers={"Authorization": f"Token {self.provider.api_key}"},
            open_timeout=8.0,
            close_timeout=2.0,
        )
        self._reader_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                if isinstance(raw, str):
                    try:
                        payload = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    await self.handle_dg_message(payload)
        except asyncio.CancelledError:
            pass
        except websockets.ConnectionClosed:
            pass
        except Exception as exc:
            await self._emit({"type": "error", "message": f"Deepgram stream error: {exc}"})

    async def handle_dg_message(self, payload: dict) -> None:
        if payload.get("type") != "Results":
            return

        transcript = (
            payload.get("channel", {})
            .get("alternatives", [{}])[0]
            .get("transcript", "")
            .strip()
        )
        is_final = bool(payload.get("is_final", False))
        speech_final = bool(payload.get("speech_final", False))

        if not is_final:
            if transcript:
                self._last_interim = transcript
                preview = f"{self._sentence_committed} {transcript}".strip() if self._sentence_committed else transcript
                await self._emit({"type": "partial", "text": preview})
            return

        if transcript:
            self._last_interim = ""
            cleaned = apply_deterministic_cleanup(
                transcript,
                dictionary=self.dictionary,
                snippets=self.snippets,
                glossary=self._glossary,
            )
            if cleaned:
                await self._emit({"type": "commit", "text": cleaned})
                self._sentence_chunks.append(cleaned)
                self._sentence_committed = " ".join(self._sentence_chunks).strip()

        if speech_final and self._sentence_committed:
            await self._finalize_sentence()

    async def _finalize_sentence(self) -> None:
        sent = self._sentence_committed
        if not sent:
            return
        if self.profile != "raw" and self.llm_processor.is_configured:
            llm_res = await self.llm_processor.process(sent, profile=self.profile)
            final_sent = llm_res.text.strip() or sent
            if final_sent != sent:
                await self._emit(
                    {
                        "type": "replace",
                        "replace_chars": len(sent),
                        "text": final_sent,
                    }
                )
                sent = final_sent

        self._completed_sentences.append(sent)
        self._sentence_chunks.clear()
        self._sentence_committed = ""

    async def feed_pcm(self, pcm_bytes: bytes) -> None:
        if self._ws is not None and pcm_bytes:
            await self._ws.send(pcm_bytes)

    async def finalize(self) -> str:
        if self._ws is not None:
            try:
                await self._ws.send(json.dumps({"type": "Finalize"}))
                await asyncio.sleep(0.35)
                await self._ws.send(json.dumps({"type": "CloseStream"}))
            except Exception:
                pass

        if self._reader_task is not None:
            try:
                await asyncio.wait_for(self._reader_task, timeout=2.0)
            except asyncio.TimeoutError:
                self._reader_task.cancel()
                await asyncio.gather(self._reader_task, return_exceptions=True)

        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

        if self._last_interim:
            tail = apply_deterministic_cleanup(
                self._last_interim,
                dictionary=self.dictionary,
                snippets=self.snippets,
                glossary=self._glossary,
            )
            self._last_interim = ""
            if tail:
                await self._emit({"type": "commit", "text": tail})
                self._sentence_chunks.append(tail)
                self._sentence_committed = " ".join(self._sentence_chunks).strip()

        await self._finalize_sentence()
        full_text = " ".join(s for s in self._completed_sentences if s).strip()
        await self._emit({"type": "done", "text": full_text})
        return full_text

    async def cancel(self) -> None:
        if self._reader_task is not None and not self._reader_task.done():
            self._reader_task.cancel()
            await asyncio.gather(self._reader_task, return_exceptions=True)
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
