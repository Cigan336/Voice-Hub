import asyncio
import json
import queue
import threading
from typing import Callable
from urllib.parse import urlparse, urlunparse
import httpx
from PySide6.QtCore import QObject, Signal
import websockets

from app.config import AppConfig
from app.local_stt import LocalGigaAMRunner


def _http_to_ws_url(base_http_url: str) -> str:
    parsed = urlparse(base_http_url.strip().rstrip("/"))
    scheme = "wss" if parsed.scheme == "https" else "ws"
    netloc = parsed.netloc
    path = f"{parsed.path}/v1/stream" if parsed.path else "/v1/stream"
    return urlunparse((scheme, netloc, path, "", "", ""))


class VoiceHubClient(QObject):
    event_received = Signal(dict)

    def __init__(self, local_runner: LocalGigaAMRunner | None = None) -> None:
        super().__init__()
        self._thread: threading.Thread | None = None
        self._audio_queue: queue.Queue[bytes | object] = queue.Queue()
        self._stop_sentinel = object()
        self._cancel_sentinel = object()
        self._active = False
        self._on_event_cb: Callable[[dict], None] | None = None
        self._local_runner = local_runner if local_runner is not None else LocalGigaAMRunner()

    def check_health(self, server_url: str, timeout: float = 2.0) -> tuple[bool, dict | str]:
        url = f"{server_url.strip().rstrip('/')}/health"
        try:
            resp = httpx.get(url, timeout=timeout, trust_env=False)
            resp.raise_for_status()
            return True, resp.json()
        except Exception as exc:
            return False, str(exc)

    def start_stream(self, config: AppConfig, on_event: Callable[[dict], None]) -> None:
        self.cancel_stream()
        self._on_event_cb = on_event
        try:
            self.event_received.disconnect()
        except Exception:
            pass
        self.event_received.connect(on_event)

        self._audio_queue = queue.Queue()
        self._active = True
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(config,),
            daemon=True,
        )
        self._thread.start()

    def send_audio(self, pcm_bytes: bytes) -> None:
        if self._active and pcm_bytes:
            self._audio_queue.put(pcm_bytes)

    def stop_stream(self) -> None:
        if self._active:
            self._audio_queue.put(self._stop_sentinel)

    def cancel_stream(self) -> None:
        if self._active:
            self._active = False
            self._audio_queue.put(self._cancel_sentinel)

    def _run_loop(self, config: AppConfig) -> None:
        if config.processing_mode == "local":
            self._local_session(config)
            return
        asyncio.run(self._ws_session(config))

    def _local_session(self, config: AppConfig) -> None:
        buf = bytearray()
        try:
            while True:
                item = self._audio_queue.get()
                if item is self._cancel_sentinel:
                    return
                if item is self._stop_sentinel:
                    break
                if isinstance(item, (bytes, bytearray)):
                    buf.extend(item)

            if not buf:
                self.event_received.emit({"type": "done", "text": ""})
                return

            text = self._local_runner.transcribe_pcm16(
                bytes(buf),
                model_path=config.local_model_path or None,
                language=config.language,
                dictionary=config.dictionary,
                snippets=config.snippets,
            )
            if text:
                self.event_received.emit({"type": "commit", "text": text})
            self.event_received.emit({"type": "done", "text": text})
        except Exception as exc:
            self.event_received.emit({"type": "error", "message": f"Локальная ошибка STT: {exc}"})
        finally:
            self._active = False

    def close(self) -> None:
        self.cancel_stream()
        self._local_runner.close()

    async def _connect_ws(self, config: AppConfig):
        urls = [config.server_url]
        if config.fallback_server_url and config.fallback_server_url != config.server_url:
            urls.append(config.fallback_server_url)

        headers = {"Authorization": f"Bearer {config.api_token}"}
        last_err: Exception | None = None
        for base_url in urls:
            ws_url = _http_to_ws_url(base_url)
            try:
                return await websockets.connect(
                    ws_url,
                    additional_headers=headers,
                    open_timeout=1.5,
                    close_timeout=2.0,
                    proxy=None,
                )
            except Exception as exc:
                last_err = exc
        raise last_err or RuntimeError("Cannot connect to Voice Hub server")

    async def _ws_session(self, config: AppConfig) -> None:
        try:
            ws = await self._connect_ws(config)
        except Exception as exc:
            self._active = False
            self.event_received.emit({"type": "error", "message": f"Сервер недоступен: {exc}"})
            return

        async with ws:
            start_msg = {
                "type": "start",
                "provider": config.provider,
                "profile": config.profile,
                "language": config.language,
                "prompt": config.prompt,
                "dictionary": config.dictionary,
                "snippets": config.snippets,
            }
            await ws.send(json.dumps(start_msg, ensure_ascii=False))

            async def sender():
                loop = asyncio.get_running_loop()
                while True:
                    item = await loop.run_in_executor(None, self._audio_queue.get)
                    if item is self._cancel_sentinel:
                        await ws.send(json.dumps({"type": "cancel"}))
                        return
                    if item is self._stop_sentinel:
                        await ws.send(json.dumps({"type": "stop"}))
                        return
                    if isinstance(item, (bytes, bytearray)):
                        await ws.send(bytes(item))

            async def receiver():
                async for raw in ws:
                    if isinstance(raw, str):
                        try:
                            event = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        self.event_received.emit(event)
                        if event.get("type") in ("done", "error"):
                            return

            send_task = asyncio.create_task(sender())
            recv_task = asyncio.create_task(receiver())
            try:
                await asyncio.gather(send_task, recv_task)
            except Exception as exc:
                self.event_received.emit({"type": "error", "message": str(exc)})
            finally:
                self._active = False
                for task in (send_task, recv_task):
                    if not task.done():
                        task.cancel()
