from enum import Enum

from app.config import AppConfig
from app.history import HistoryStore
from app.sounds import play_cue


class SessionState(str, Enum):
    IDLE = "idle"
    RECORDING = "recording"
    FINALIZING = "finalizing"


class DictationController:
    def __init__(
        self,
        config: AppConfig,
        history: HistoryStore,
        overlay,
        audio,
        client,
        injector,
        hotkey_manager=None,
        llm_cleaner=None,
    ) -> None:
        self.config = config
        self.history = history
        self.overlay = overlay
        self.audio = audio
        self.client = client
        self.injector = injector
        self.hotkey_manager = hotkey_manager
        self.llm_cleaner = llm_cleaner

        self.state = SessionState.IDLE
        self._target_hwnd: int = 0
        self._typed_chars_in_session: int = 0
        self._committed_chunks: list[str] = []

    def toggle(self) -> None:
        if self.state == SessionState.IDLE:
            self._start_session()
        elif self.state == SessionState.RECORDING:
            self._stop_session()

    def _start_session(self) -> None:
        self.state = SessionState.RECORDING
        self._target_hwnd = self.injector.current_hwnd()
        self._typed_chars_in_session = 0
        self._committed_chunks = []

        if self.hotkey_manager is not None:
            self.hotkey_manager.register_cancel_esc()

        play_cue("start", enabled=self.config.sounds_enabled)
        self.overlay.show_recording()
        self.client.start_stream(self.config, self.handle_server_event)
        self.audio.start(on_chunk=self.client.send_audio, on_level=self.overlay.set_level)

    def _stop_session(self) -> None:
        self.state = SessionState.FINALIZING
        self.audio.stop()
        if self.hotkey_manager is not None:
            self.hotkey_manager.unregister_cancel_esc()
        play_cue("stop", enabled=self.config.sounds_enabled)
        self.overlay.show_finalizing()
        self.client.stop_stream()

    def cancel(self) -> None:
        if self.state == SessionState.IDLE:
            return
        self.state = SessionState.IDLE
        self.audio.stop()
        if self.hotkey_manager is not None:
            self.hotkey_manager.unregister_cancel_esc()
        self.client.cancel_stream()
        play_cue("cancel", enabled=self.config.sounds_enabled)
        self.overlay.hide_pill()

    def handle_server_event(self, event: dict) -> None:
        etype = event.get("type")
        text = str(event.get("text", "") or "")

        if etype == "partial":
            self.overlay.set_partial(text)
            return

        if etype == "commit":
            if not text:
                return
            self._committed_chunks.append(text)
            self.overlay.set_partial(text)
            if self.config.delivery_mode == "live_replace":
                prefix = " " if self._typed_chars_in_session > 0 else ""
                chunk_to_type = prefix + text
                ok = self.injector.type_text(chunk_to_type, expected_hwnd=self._target_hwnd)
                if ok:
                    self._typed_chars_in_session += len(chunk_to_type)
            return

        if etype == "replace":
            replace_chars = int(event.get("replace_chars", 0) or 0)
            if self.config.delivery_mode == "live_replace":
                ok = self.injector.replace_last(
                    replace_chars,
                    text,
                    expected_hwnd=self._target_hwnd,
                )
                if ok:
                    self._typed_chars_in_session = max(
                        0, self._typed_chars_in_session - replace_chars + len(text)
                    )
            self.overlay.set_partial(text)
            return

        if etype == "done":
            self.audio.stop()
            if self.hotkey_manager is not None:
                self.hotkey_manager.unregister_cancel_esc()
            self.state = SessionState.IDLE

            final_text = text.strip()
            if not final_text:
                self.overlay.hide_pill()
                return

            if (
                self.config.llm_cleanup_enabled
                and self.llm_cleaner is not None
                and self.config.profile in ("chat", "clean")
                and self.config.llm_api_key
            ):
                self.overlay.show_finalizing()
                cleaned = self.llm_cleaner.cleanup(final_text, self.config.profile, self.config)
                if cleaned and cleaned != final_text:
                    if self.config.delivery_mode == "live_replace" and self._typed_chars_in_session > 0:
                        ok = self.injector.replace_last(
                            self._typed_chars_in_session,
                            cleaned,
                            expected_hwnd=self._target_hwnd,
                        )
                        if not ok:
                            self.history.add(
                                cleaned,
                                provider=self.config.provider,
                                profile=self.config.profile,
                            )
                            self.overlay.show_fallback(
                                cleaned,
                                reason="Фокус изменился — скопируйте текст",
                            )
                            return
                        self._typed_chars_in_session = len(cleaned)
                    final_text = cleaned

            self.history.add(
                final_text,
                provider=self.config.provider,
                profile=self.config.profile,
            )

            if self.config.delivery_mode == "phrases":
                ok = self.injector.type_text(final_text, expected_hwnd=self._target_hwnd)
                if not ok:
                    self.overlay.show_fallback(
                        final_text,
                        reason="Фокус изменился — скопируйте текст",
                    )
                    return
            elif self._typed_chars_in_session == 0:
                # Try final insert if nothing was typed live yet; show copy pill if window changed
                ok = self.injector.type_text(final_text, expected_hwnd=self._target_hwnd)
                if not ok:
                    self.overlay.show_fallback(
                        final_text,
                        reason="Фокус изменился — скопируйте текст",
                    )
                    return
            elif self.injector.current_hwnd() != self._target_hwnd and self._target_hwnd != 0:
                self.overlay.show_fallback(
                    final_text,
                    reason="Окно сменилось — полный текст готов",
                )
                return

            self.overlay.hide_pill()
            return

        if etype == "error":
            self.audio.stop()
            if self.hotkey_manager is not None:
                self.hotkey_manager.unregister_cancel_esc()
            self.state = SessionState.IDLE
            msg = str(event.get("message", "Ошибка распознавания"))
            self.overlay.show_fallback("", reason=msg)
