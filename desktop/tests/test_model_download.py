from pathlib import Path

import httpx
import pytest

from app.local_stt import DEFAULT_LOCAL_MODEL_URL, download_local_model


class _FakeStreamResponse:
    def __init__(self, chunks: list[bytes], *, status_code: int = 200, fail_on_second: bool = False):
        self._chunks = chunks
        self.status_code = status_code
        self._fail_on_second = fail_on_second
        total = sum(len(c) for c in chunks)
        self.headers = {"Content-Length": str(total)}

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            req = httpx.Request("GET", DEFAULT_LOCAL_MODEL_URL)
            resp = httpx.Response(self.status_code, request=req)
            raise httpx.HTTPStatusError("HTTP error", request=req, response=resp)

    def iter_bytes(self, chunk_size: int = 1024):
        for idx, chunk in enumerate(self._chunks):
            if self._fail_on_second and idx == 1:
                raise httpx.ReadError("network drop")
            yield chunk


class _FakeClient:
    def __init__(self, response: _FakeStreamResponse, **kwargs):
        self._response = response

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def stream(self, method: str, url: str):
        assert method == "GET"
        return self._response


def test_download_local_model_atomic_success(tmp_path: Path, monkeypatch):
    dest = tmp_path / "models" / "GigaAM-Dev-Q8_0.gguf"
    payload = [b"hello-", b"gguf-bytes"]
    seen_progress: list[tuple[int, int | None]] = []

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: _FakeClient(_FakeStreamResponse(payload), **kwargs),
    )

    out = download_local_model(dest, progress_cb=lambda d, t: seen_progress.append((d, t)))
    assert out == dest
    assert dest.exists()
    assert dest.read_bytes() == b"hello-gguf-bytes"
    assert not dest.with_suffix(".gguf.part").exists()
    assert seen_progress == [(6, 16), (16, 16)]


def test_download_local_model_cleans_part_on_error(tmp_path: Path, monkeypatch):
    dest = tmp_path / "models" / "GigaAM-Dev-Q8_0.gguf"
    payload = [b"partial-", b"never-written"]

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: _FakeClient(_FakeStreamResponse(payload, fail_on_second=True), **kwargs),
    )

    with pytest.raises(httpx.ReadError):
        download_local_model(dest)

    assert not dest.exists()
    assert not dest.with_suffix(".gguf.part").exists()
