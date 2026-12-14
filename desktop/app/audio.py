from collections import deque
from typing import Callable
import numpy as np


def list_input_devices() -> list[tuple[int, str]]:
    try:
        import sounddevice as sd

        devices = []
        for idx, dev in enumerate(sd.query_devices()):
            if dev.get("max_input_channels", 0) > 0:
                devices.append((idx, str(dev.get("name", f"Device {idx}"))))
        return devices
    except Exception:
        return []


class AudioRecorder:
    def __init__(
        self,
        sample_rate: int = 16000,
        chunk_ms: int = 100,
        preroll_chunks: int = 4,
        vad_rms_threshold: float = 220.0,
        vad_hangover_chunks: int = 12,
        device_index: int | None = None,
        use_vad_drop: bool = False,
    ) -> None:
        self.sample_rate = sample_rate
        self.chunk_samples = int(sample_rate * chunk_ms / 1000)
        self.preroll_chunks = preroll_chunks
        self.vad_rms_threshold = vad_rms_threshold
        self.vad_hangover_chunks = vad_hangover_chunks
        self.device_index = device_index
        self.use_vad_drop = use_vad_drop

        self._stream = None
        self._preroll: deque[bytes] = deque(maxlen=preroll_chunks)
        self._hangover_left = 0
        self._speech_seen = False

    def start(
        self,
        on_chunk: Callable[[bytes], None],
        on_level: Callable[[float], None],
    ) -> None:
        self.stop()
        import sounddevice as sd

        self._preroll.clear()
        self._hangover_left = 0
        self._speech_seen = False

        def callback(indata, frames, time_info, status):
            pcm = bytes(indata)
            samples = np.frombuffer(pcm, dtype=np.int16)
            rms = float(np.sqrt(np.mean(samples.astype(np.float32) ** 2))) if samples.size else 0.0
            norm_level = min(1.0, rms / 4500.0)
            on_level(norm_level)

            if not self.use_vad_drop:
                on_chunk(pcm)
                return

            if rms >= self.vad_rms_threshold:
                if not self._speech_seen and self._preroll:
                    for old in self._preroll:
                        on_chunk(old)
                    self._preroll.clear()
                self._speech_seen = True
                self._hangover_left = self.vad_hangover_chunks
                on_chunk(pcm)
            elif self._hangover_left > 0:
                self._hangover_left -= 1
                on_chunk(pcm)
            else:
                self._speech_seen = False
                self._preroll.append(pcm)

        self._stream = sd.RawInputStream(
            samplerate=self.sample_rate,
            blocksize=self.chunk_samples,
            device=self.device_index,
            channels=1,
            dtype="int16",
            callback=callback,
        )
        self._stream.start()

    def stop(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
