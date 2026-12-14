from __future__ import annotations

import os
from pathlib import Path
import re
import threading
from typing import Callable
import httpx
import numpy as np

from app.config import default_data_dir


DEFAULT_LOCAL_MODEL_FILENAME = "GigaAM-Dev-Q8_0.gguf"
DEFAULT_LOCAL_MODEL_URL = (
    "https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF/resolve/main/GigaAM-Dev-Q8_0.gguf"
)


def default_local_model_path() -> Path:
    return default_data_dir() / "models" / DEFAULT_LOCAL_MODEL_FILENAME


def download_local_model(
    target: Path | None = None,
    *,
    url: str = DEFAULT_LOCAL_MODEL_URL,
    progress_cb: Callable[[int, int | None], None] | None = None,
    timeout: float = 60.0,
) -> Path:
    """Download GigaAM-Dev GGUF weights atomically via a temporary .part file."""
    dest = Path(target).expanduser() if target else default_local_model_path()
    if dest.exists() and dest.stat().st_size > 0:
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                total_raw = response.headers.get("Content-Length")
                total = int(total_raw) if total_raw and total_raw.isdigit() else None
                downloaded = 0
                with part.open("wb") as fh:
                    for chunk in response.iter_bytes(chunk_size=1024 * 256):
                        if not chunk:
                            continue
                        fh.write(chunk)
                        downloaded += len(chunk)
                        if progress_cb is not None:
                            progress_cb(downloaded, total)
        if not part.exists() or part.stat().st_size <= 0:
            raise RuntimeError("Скачанный файл модели пуст.")
        os.replace(part, dest)
        return dest
    except Exception:
        if part.exists():
            try:
                part.unlink()
            except OSError:
                pass
        raise


def _apply_replacements(text: str, mapping: dict[str, str]) -> str:
    if not text or not mapping:
        return text
    keys = sorted((k for k in mapping if k and k.strip()), key=len, reverse=True)
    if not keys:
        return text
    lower_map = {k.strip().lower(): mapping[k] for k in keys}
    pattern = re.compile(
        r"(?<!\w)(" + "|".join(re.escape(k.strip()) for k in keys) + r")(?!\w)",
        flags=re.IGNORECASE | re.UNICODE,
    )
    return pattern.sub(lambda m: lower_map.get(m.group(1).lower(), m.group(1)), text)


def _apply_local_cleanup(
    text: str,
    dictionary: dict[str, str] | None = None,
    snippets: dict[str, str] | None = None,
) -> str:
    result = text or ""
    if snippets:
        result = _apply_replacements(result, snippets)
    if dictionary:
        result = _apply_replacements(result, dictionary)
    if not result:
        return ""
    cleaned = re.sub(r"[ \t]{2,}", " ", result)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    return cleaned.strip()


class LocalGigaAMRunner:
    """Runs GigaAM-Dev GGUF locally on the Windows PC via transcribe-cpp (Vulkan GPU / CPU)."""

    def __init__(self, *, auto_download: bool = True) -> None:
        self._lock = threading.Lock()
        self._model = None
        self._loaded_path: str = ""
        self.active_backend: str = ""
        self._auto_download = auto_download

    def _ensure_model(self, model_path: str | Path | None = None):
        explicit_path = bool(model_path and str(model_path).strip())
        target = Path(model_path).expanduser() if explicit_path else default_local_model_path()
        if not target.exists():
            if not explicit_path and self._auto_download:
                download_local_model(target)
            else:
                raise RuntimeError(
                    f"Локальная модель не найдена: {target}. "
                    "Скачайте GigaAM-Dev-Q8_0.gguf или переключитесь на сервер."
                )

        target_str = str(target)
        if self._model is not None and self._loaded_path == target_str:
            return self._model

        self.close()
        try:
            import transcribe_cpp
        except ImportError as exc:
            raise RuntimeError(
                "Модуль transcribe-cpp не установлен в .venv (pip install transcribe-cpp)."
            ) from exc

        model = transcribe_cpp.Model(target_str, backend="cpu")

        self._model = model
        self._loaded_path = target_str
        self.active_backend = str(getattr(model, "backend", "cpu"))
        return self._model

    def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        model_path: str | Path | None = None,
        language: str = "ru",
        dictionary: dict[str, str] | None = None,
        snippets: dict[str, str] | None = None,
    ) -> str:
        if not pcm_bytes:
            return ""
        aligned = len(pcm_bytes) - (len(pcm_bytes) % 2)
        if aligned <= 0:
            return ""

        samples = np.frombuffer(pcm_bytes[:aligned], dtype=np.int16).astype(np.float32) / 32768.0
        lang = (language or "").strip().lower()
        lang_arg = "ru" if not lang or lang in ("multi", "auto") else lang
        threads = min(4, max(1, (os.cpu_count() or 4) // 2 or 4))

        with self._lock:
            model = self._ensure_model(model_path)
            with model.session(n_threads=threads) as session:
                result = session.run(samples, timestamps="none", language=lang_arg)

        raw_text = str(getattr(result, "text", "") or "").strip()
        return _apply_local_cleanup(raw_text, dictionary=dictionary, snippets=snippets)

    def close(self) -> None:
        if self._model is not None:
            close_fn = getattr(self._model, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass
            self._model = None
            self._loaded_path = ""
            self.active_backend = ""


def _cli_main() -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Manage local GigaAM-Dev GGUF model.")
    parser.add_argument("--download", action="store_true", help="Download default GigaAM-Dev model if missing.")
    parser.add_argument("--output", type=Path, default=None, help="Optional target file path.")
    args = parser.parse_args()

    if not args.download:
        parser.print_help()
        return 0

    dest = Path(args.output).expanduser() if args.output else default_local_model_path()
    if dest.exists() and dest.stat().st_size > 0:
        print(f"Модель уже установлена: {dest}")
        return 0

    print(f"Скачивание GigaAM-Dev-Q8_0.gguf -> {dest}")
    last_pct = -1

    def _on_progress(done: int, total: int | None) -> None:
        nonlocal last_pct
        if total and total > 0:
            pct = int(done * 100 / total)
            if pct >= last_pct + 5 or pct == 100:
                last_pct = pct
                mb_done = done / (1024 * 1024)
                mb_total = total / (1024 * 1024)
                sys.stdout.write(f"\r  {mb_done:6.1f} / {mb_total:6.1f} МБ ({pct:3d}%)")
                sys.stdout.flush()

    download_local_model(dest, progress_cb=_on_progress)
    print("\nГотово.")
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli_main())
