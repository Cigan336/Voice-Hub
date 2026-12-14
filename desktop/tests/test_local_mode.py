import os
import struct
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from app.client import VoiceHubClient
from app.config import AppConfig
from app.local_stt import _apply_local_cleanup
from app.ui.settings_window import SettingsWindow
from app.ui.tray import VoiceHubTray


class _StubHistory:
    def list_recent(self, limit: int = 100):
        return []

    def clear(self):
        pass


class _StubRunner:
    def __init__(self, result_text: str = "Локальный текст Docker") -> None:
        self.result_text = result_text
        self.calls: list[dict] = []
        self.closed = False

    def transcribe_pcm16(
        self,
        pcm_bytes: bytes,
        *,
        model_path=None,
        language: str = "ru",
        dictionary=None,
        snippets=None,
    ) -> str:
        self.calls.append(
            {
                "bytes": len(pcm_bytes),
                "model_path": model_path,
                "language": language,
            }
        )
        return _apply_local_cleanup(self.result_text, dictionary=dictionary, snippets=snippets)

    def close(self) -> None:
        self.closed = True


def test_config_processing_mode_default_and_roundtrip(tmp_path):
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig.load(cfg_path)
    assert cfg.processing_mode == "local"

    cfg.processing_mode = "server"
    cfg.save(cfg_path)
    reloaded = AppConfig.load(cfg_path)
    assert reloaded.processing_mode == "server"


def test_voice_hub_client_local_mode_flow_and_cancel():
    app = QApplication.instance() or QApplication([])
    runner = _StubRunner(result_text="запустил докер на хоумсервер")
    client = VoiceHubClient(local_runner=runner)

    cfg = AppConfig(
        processing_mode="local",
        language="ru",
        dictionary={"докер": "Docker"},
        snippets={"хоумсервер": "127.0.0.1"},
    )
    events: list[dict] = []
    client.start_stream(cfg, events.append)
    client.send_audio(struct.pack("<4h", 10, 20, 30, 40))
    client.stop_stream()

    assert client._thread is not None
    client._thread.join(timeout=3.0)
    for _ in range(10):
        app.processEvents()
        if any(e.get("type") == "done" for e in events):
            break
        time.sleep(0.01)

    assert events == [
        {"type": "commit", "text": "запустил Docker на 127.0.0.1"},
        {"type": "done", "text": "запустил Docker на 127.0.0.1"},
    ]
    assert len(runner.calls) == 1

    # Cancel flow skips transcription
    cancel_events: list[dict] = []
    client.start_stream(cfg, cancel_events.append)
    client.send_audio(struct.pack("<4h", 1, 2, 3, 4))
    client.cancel_stream()
    client._thread.join(timeout=3.0)
    app.processEvents()
    assert len(runner.calls) == 1
    assert cancel_events == []

    client.close()
    assert runner.closed is True


def test_ui_processing_mode_switcher_in_tray_and_settings(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(processing_mode="local", provider="gigaam")
    monkeypatch.setattr(AppConfig, "default_path", classmethod(lambda cls: cfg_path))
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)

    tray = VoiceHubTray(
        provider="gigaam",
        profile="raw",
        delivery_mode="live_replace",
        processing_mode="server",
    )
    assert set(tray._mode_actions.keys()) == {"server", "local"}
    tray.sync_choices("gigaam", "raw", "live_replace", processing_mode="local")
    assert tray._mode_actions["local"].isChecked()

    win = SettingsWindow(config=cfg, history=_StubHistory(), client=VoiceHubClient(local_runner=_StubRunner()))
    assert win._processing_mode.currentData() == "local"
    win._processing_mode.setCurrentIndex(win._processing_mode.findData("server"))
    win._save()

    reloaded = AppConfig.load(cfg_path)
    assert reloaded.processing_mode == "server"

    win.close()
    tray.hide()
    win.deleteLater()
    tray.deleteLater()
    app.processEvents()
