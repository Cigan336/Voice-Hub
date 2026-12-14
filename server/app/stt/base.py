from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class TranscribeResult:
    text: str
    language: str = "ru"


class STTProvider(ABC):
    @abstractmethod
    async def transcribe_bytes(
        self,
        audio_bytes: bytes,
        filename: str = "audio.wav",
        language: str | None = None,
        prompt: str | None = None,
    ) -> TranscribeResult:
        """Transcribe an encoded audio/video file (wav, ogg, mp3, mp4, etc.)."""

    @abstractmethod
    async def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        sample_rate: int = 16000,
        language: str | None = None,
        prompt: str | None = None,
        beam_size: int = 1,
    ) -> TranscribeResult:
        """Transcribe raw 16-bit signed little-endian mono PCM audio."""
