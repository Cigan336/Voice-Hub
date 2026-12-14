import sys
from pathlib import Path
from PySide6.QtWidgets import QApplication, QMessageBox

DESKTOP_DIR = Path(__file__).resolve().parent
if str(DESKTOP_DIR) not in sys.path:
    sys.path.insert(0, str(DESKTOP_DIR))

from app.audio import AudioRecorder
from app.client import VoiceHubClient
from app.config import AppConfig
from app.controller import DictationController, SessionState
from app.history import HistoryStore
from app.hotkey import GlobalHotkeyManager
from app.injector import TextInjector
from app.llm_cleanup import ClientLLMCleaner
from app.ui.overlay import OverlayPill
from app.ui.settings_window import SettingsWindow
from app.ui.tray import VoiceHubTray


def main() -> int:
    qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)

    config = AppConfig.load()
    history = HistoryStore()
    overlay = OverlayPill()
    audio = AudioRecorder(device_index=config.microphone_index)
    client = VoiceHubClient()
    injector = TextInjector(clipboard=None)
    hotkeys = GlobalHotkeyManager(qt_app)
    llm_cleaner = ClientLLMCleaner()

    controller = DictationController(
        config=config,
        history=history,
        overlay=overlay,
        audio=audio,
        client=client,
        injector=injector,
        hotkey_manager=hotkeys,
        llm_cleaner=llm_cleaner,
    )

    tray = VoiceHubTray(
        config.provider,
        config.profile,
        config.delivery_mode,
        processing_mode=config.processing_mode,
    )
    settings_win = SettingsWindow(config, history, client)

    def _toggle_and_sync():
        controller.toggle()
        tray.set_recording(controller.state == SessionState.RECORDING)

    def _cancel_and_sync():
        controller.cancel()
        tray.set_recording(False)

    orig_handle_event = controller.handle_server_event

    def _handle_event_with_tray_sync(event: dict):
        orig_handle_event(event)
        if event.get("type") in ("done", "error"):
            tray.set_recording(False)
            settings_win.refresh_history()

    controller.handle_server_event = _handle_event_with_tray_sync

    hotkeys.toggle_triggered.connect(_toggle_and_sync)
    hotkeys.cancel_triggered.connect(_cancel_and_sync)
    tray.toggle_requested.connect(_toggle_and_sync)

    def _on_processing_mode(val: str):
        config.processing_mode = val
        config.save()

    def _on_provider(val: str):
        config.provider = val
        config.save()

    def _on_profile(val: str):
        config.profile = val
        config.save()

    def _on_delivery(val: str):
        config.delivery_mode = val
        config.save()

    def _on_settings_saved(new_cfg: AppConfig):
        audio.device_index = new_cfg.microphone_index
        tray.sync_choices(
            new_cfg.provider,
            new_cfg.profile,
            new_cfg.delivery_mode,
            processing_mode=new_cfg.processing_mode,
        )
        if not hotkeys.register_toggle(new_cfg.hotkey):
            QMessageBox.warning(
                settings_win,
                "Voice Hub",
                f"Не удалось зарегистрировать хоткей '{new_cfg.hotkey}'. Возможно, он занят другой программой.",
            )

    tray.processing_mode_changed.connect(_on_processing_mode)
    tray.provider_changed.connect(_on_provider)
    tray.profile_changed.connect(_on_profile)
    tray.delivery_changed.connect(_on_delivery)
    tray.open_settings_requested.connect(lambda: (settings_win.refresh_history(), settings_win.show(), settings_win.raise_()))
    settings_win.config_saved.connect(_on_settings_saved)

    def _quit():
        controller.cancel()
        client.close()
        hotkeys.cleanup()
        history.close()
        qt_app.quit()

    tray.quit_requested.connect(_quit)
    tray.show()

    if not hotkeys.register_toggle(config.hotkey):
        tray.showMessage(
            "Voice Hub",
            f"Хоткей {config.hotkey} занят — выберите другой в настройках.",
            tray.MessageIcon.Warning,
            4000,
        )

    if not config.api_token:
        tray.showMessage(
            "Voice Hub",
            "Откройте настройки в трее, чтобы указать API Token сервера.",
            tray.MessageIcon.Information,
            4000,
        )

    return qt_app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
