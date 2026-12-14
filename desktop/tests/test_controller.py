from pathlib import Path

from app.config import AppConfig
from app.controller import DictationController, SessionState
from app.history import HistoryStore


class FakeOverlay:
    def __init__(self):
        self.visible = False
        self.state = "idle"
        self.partial_text = ""
        self.fallback_text = None

    def show_recording(self):
        self.visible = True
        self.state = "recording"
        self.fallback_text = None

    def show_finalizing(self):
        self.state = "finalizing"

    def set_partial(self, text: str):
        self.partial_text = text

    def set_level(self, level: float):
        pass

    def show_fallback(self, text: str, reason: str = ""):
        self.visible = True
        self.state = "fallback"
        self.fallback_text = text

    def hide_pill(self):
        self.visible = False
        self.state = "idle"


class FakeAudio:
    def __init__(self):
        self.running = False

    def start(self, on_chunk, on_level):
        self.running = True

    def stop(self):
        self.running = False


class FakeClient:
    def __init__(self):
        self.started = False
        self.stopped = False
        self.cancelled = False

    def start_stream(self, config, on_event):
        self.started = True
        self.on_event = on_event

    def send_audio(self, pcm: bytes):
        pass

    def stop_stream(self):
        self.stopped = True

    def cancel_stream(self):
        self.cancelled = True


class FakeInjector:
    def __init__(self, succeed: bool = True):
        self.succeed = succeed
        self.typed: list[str] = []
        self.replaces: list[tuple[int, str]] = []

    def current_hwnd(self) -> int:
        return 101

    def type_text(self, text: str, expected_hwnd: int | None = None) -> bool:
        if not self.succeed:
            return False
        self.typed.append(text)
        return True

    def replace_last(self, replace_chars: int, new_text: str, expected_hwnd: int | None = None) -> bool:
        if not self.succeed:
            return False
        self.replaces.append((replace_chars, new_text))
        return True


def test_controller_live_replace_flow(tmp_path: Path):
    cfg = AppConfig(delivery_mode="live_replace", sounds_enabled=False)
    history = HistoryStore(tmp_path / "h.db")
    overlay = FakeOverlay()
    audio = FakeAudio()
    client = FakeClient()
    injector = FakeInjector(succeed=True)

    ctrl = DictationController(
        config=cfg,
        history=history,
        overlay=overlay,
        audio=audio,
        client=client,
        injector=injector,
    )

    ctrl.toggle()
    assert ctrl.state == SessionState.RECORDING
    assert overlay.visible is True
    assert audio.running is True
    assert client.started is True

    # partial does not type into window, only updates overlay
    ctrl.handle_server_event({"type": "partial", "text": "привет мир"})
    assert overlay.partial_text == "привет мир"
    assert injector.typed == []

    # commit types into active window
    ctrl.handle_server_event({"type": "commit", "text": "привет"})
    assert injector.typed == ["привет"]

    # second commit gets automatic space separator
    ctrl.handle_server_event({"type": "commit", "text": "мир"})
    assert injector.typed == ["привет", " мир"]

    # replace adjusts current sentence
    ctrl.handle_server_event({"type": "replace", "replace_chars": len("привет мир"), "text": "Привет, мир!"})
    assert injector.replaces == [(len("привет мир"), "Привет, мир!")]

    ctrl.toggle()
    assert ctrl.state == SessionState.FINALIZING
    assert client.stopped is True

    ctrl.handle_server_event({"type": "done", "text": "Привет, мир!"})
    assert ctrl.state == SessionState.IDLE
    assert overlay.visible is False
    assert history.list_recent()[0].text == "Привет, мир!"
    history.close()


def test_controller_phrases_mode_and_fallback_on_focus_loss(tmp_path: Path):
    cfg = AppConfig(delivery_mode="phrases", sounds_enabled=False)
    history = HistoryStore(tmp_path / "h.db")
    overlay = FakeOverlay()
    audio = FakeAudio()
    client = FakeClient()
    injector = FakeInjector(succeed=False)  # simulate focus changed

    ctrl = DictationController(
        config=cfg,
        history=history,
        overlay=overlay,
        audio=audio,
        client=client,
        injector=injector,
    )

    ctrl.toggle()
    ctrl.handle_server_event({"type": "commit", "text": "черновик"})
    # phrases mode does not type live commits
    assert injector.typed == []

    ctrl.toggle()
    ctrl.handle_server_event({"type": "done", "text": "Итоговый текст фразы"})

    assert ctrl.state == SessionState.IDLE
    assert overlay.fallback_text == "Итоговый текст фразы"
    assert overlay.visible is True
    assert history.list_recent()[0].text == "Итоговый текст фразы"
    history.close()


def test_controller_cancel_stops_without_saving(tmp_path: Path):
    cfg = AppConfig(sounds_enabled=False)
    history = HistoryStore(tmp_path / "h.db")
    overlay = FakeOverlay()
    audio = FakeAudio()
    client = FakeClient()
    injector = FakeInjector()

    ctrl = DictationController(
        config=cfg,
        history=history,
        overlay=overlay,
        audio=audio,
        client=client,
        injector=injector,
    )

    ctrl.toggle()
    ctrl.cancel()
    assert ctrl.state == SessionState.IDLE
    assert audio.running is False
    assert client.cancelled is True
    assert overlay.visible is False
    assert history.list_recent() == []
    history.close()
