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
        return True, {"model": "nova-3", "gigaam_configured": True, "tinyasr_configured": True}


def test_settings_window_and_tray_include_gigaam(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig(provider="gigaam")
    monkeypatch.setattr(AppConfig, "default_path", classmethod(lambda cls: cfg_path))
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.Ok)

    tray = VoiceHubTray(provider="tinyasr", profile="raw", delivery_mode="live_replace")
    assert "gigaam" in tray._prov_actions
    assert "deepgram" not in tray._prov_actions
    tray.sync_choices("gigaam", "raw", "live_replace")
    assert tray._prov_actions["gigaam"].isChecked()

    win = SettingsWindow(config=cfg, history=_StubHistory(), client=_StubClient())
    assert win._provider.findData("gigaam") == 0
    assert win._provider.findData("deepgram") == -1
    assert win._provider.currentData() == "gigaam"

    win._check_server()
    assert "GigaAM-Dev" in win._test_status.text()
    assert "tinyasr" in win._test_status.text()

    win._save()
    reloaded = AppConfig.load(cfg_path)
    assert reloaded.provider == "gigaam"

    win.close()
    tray.hide()
    win.deleteLater()
    tray.deleteLater()
    app.processEvents()
