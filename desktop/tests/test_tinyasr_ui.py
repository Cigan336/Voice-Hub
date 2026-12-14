import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from app.config import AppConfig
from app.ui.settings_window import SettingsWindow
from app.ui.tray import VoiceHubTray


class _StubHistory:
    def list_recent(self, limit: int = 100):
        return []

    def clear(self):
        pass


class _StubClient:
    def check_health(self, url: str):
        return True, {"model": "nova-3", "tinyasr_configured": True}


def test_settings_window_and_tray_include_tinyasr(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(provider="tinyasr")
    monkeypatch.setattr(AppConfig, "default_path", classmethod(lambda cls: cfg_path))
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)

    tray = VoiceHubTray(provider="deepgram", profile="raw", delivery_mode="live_replace")
    assert "tinyasr" in tray._prov_actions
    tray.sync_choices("tinyasr", "raw", "live_replace")
    assert tray._prov_actions["tinyasr"].isChecked()

    win = SettingsWindow(config=cfg, history=_StubHistory(), client=_StubClient())
    idx = win._provider.findData("tinyasr")
    assert idx >= 0
    assert win._provider.currentData() == "tinyasr"

    win._check_server()
    assert "tinyasr" in win._test_status.text()

    win._save()
    reloaded = AppConfig.load(cfg_path)
    assert reloaded.provider == "tinyasr"

    win.close()
    tray.hide()
    win.deleteLater()
    tray.deleteLater()
    app.processEvents()
