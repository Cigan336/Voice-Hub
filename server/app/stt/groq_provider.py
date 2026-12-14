import io
import wave
import httpx

from app.stt.base import STTProvider, TranscribeResult


class GroqSTTProvider(STTProvider):
    def __init__(
        self,
        api_key: str,
        model: str = "whisper-large-v3-turbo",
        base_url: str = "https://api.groq.com/openai/v1",
        timeout_sec: float = 20.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = (base_url or "https://api.groq.com/openai/v1").rstrip("/")
        self.timeout_sec = timeout_sec
        self._http_client = http_client

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/audio/transcriptions"

    async def transcribe_bytes(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscribeResult:
        if not self.api_key:
            raise RuntimeError("GROQ_API_KEY is not configured on the server")

        data: dict[str, str] = {"model": self.model}
        if language and language != "multi":
            data["language"] = language
        if prompt:
            data["prompt"] = prompt

        files = {"file": (filename, audio_bytes, "application/octet-stream")}
        headers = {"Authorization": f"Bearer {self.api_key}"}

        if self._http_client is not None:
            resp = await self._http_client.post(
                self.api_url,
                headers=headers,
                data=data,
                files=files,
                timeout=self.timeout_sec,
            )
        else:
            async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                resp = await client.post(
                    self.api_url,
                    headers=headers,
                    data=data,
                    files=files,
                )

        resp.raise_for_status()
        payload = resp.json()
        return TranscribeResult(
            text=str(payload.get("text", "")).strip(),
            language=language or str(payload.get("language", "ru")),
        )

    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        if not pcm_bytes:
            return TranscribeResult(text="", language=language or "ru")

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
