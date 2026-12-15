import asyncio
from pathlib import Path
import pytest

from app.stt.tinyasr_provider import decode_audio_to_f32le


class _DummyProc:
    def __init__(self, returncode: int, stdout: bytes = b"", stderr: bytes = b"") -> None:
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr

    async def communicate(self, _input=None):
        return self._stdout, self._stderr

    def kill(self) -> None:
        pass

    async def wait(self) -> int:
        return self.returncode


@pytest.mark.asyncio
async def test_decode_audio_uses_seekable_temp_file_and_vn(monkeypatch):
    captured: dict = {}

    async def fake_exec(*args, **kwargs):
        captured["args"] = list(args)
        captured["stdin"] = kwargs.get("stdin")
        input_idx = captured["args"].index("-i") + 1
        tmp_path = Path(captured["args"][input_idx])
        captured["tmp_path"] = tmp_path
        captured["existed_during_call"] = tmp_path.exists()
        captured["bytes_during_call"] = tmp_path.read_bytes()
        return _DummyProc(returncode=0, stdout=b"\x00\x00\x80\x3f")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    out = await decode_audio_to_f32le(b"fake-mp4-data", filename="circle.mp4")

    assert out == b"\x00\x00\x80\x3f"
    assert "pipe:0" not in captured["args"]
    assert "-vn" in captured["args"]
    assert captured["stdin"] == asyncio.subprocess.DEVNULL
    assert captured["existed_during_call"] is True
    assert captured["bytes_during_call"] == b"fake-mp4-data"
    assert captured["tmp_path"].suffix == ".mp4"
    assert not captured["tmp_path"].exists()


@pytest.mark.asyncio
async def test_decode_audio_cleans_up_temp_file_on_error(monkeypatch):
    captured: dict = {}

    async def fake_exec(*args, **kwargs):
        input_idx = list(args).index("-i") + 1
        captured["tmp_path"] = Path(args[input_idx])
        return _DummyProc(returncode=1, stderr=b"invalid stream")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_exec)

    with pytest.raises(RuntimeError, match="ffmpeg decode failed: invalid stream"):
        await decode_audio_to_f32le(b"broken-mp4", filename="../../circle.MP4")

    assert captured["tmp_path"].suffix == ".mp4"
    assert not captured["tmp_path"].exists()
