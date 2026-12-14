import io
import math
import struct
import sys
import wave


def _synth_tone_wav(tones: list[tuple[float, float, float]], sample_rate: int = 22050) -> bytes:
    frames = bytearray()
    for freq, dur_sec, amp in tones:
        count = int(sample_rate * dur_sec)
        fade = max(1, int(sample_rate * 0.015))
        for i in range(count):
            env = 1.0
            if i < fade:
                env = i / fade
            elif i > count - fade:
                env = (count - i) / fade
            val = int(32767 * amp * env * math.sin(2 * math.pi * freq * i / sample_rate))
            frames.extend(struct.pack("<h", max(-32768, min(32767, val))))

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))
    return buf.getvalue()


_START_WAV = _synth_tone_wav([(587.33, 0.055, 0.16), (880.0, 0.08, 0.18)])
_STOP_WAV = _synth_tone_wav([(783.99, 0.05, 0.15), (523.25, 0.075, 0.14)])
_CANCEL_WAV = _synth_tone_wav([(392.0, 0.07, 0.15), (293.66, 0.09, 0.14)])


def play_cue(kind: str, enabled: bool = True) -> None:
    if not enabled or sys.platform != "win32":
        return
    try:
        import winsound

        payload = {
            "start": _START_WAV,
            "stop": _STOP_WAV,
            "cancel": _CANCEL_WAV,
        }.get(kind)
        if payload:
            winsound.PlaySound(payload, winsound.SND_MEMORY | winsound.SND_ASYNC)
    except Exception:
        pass
