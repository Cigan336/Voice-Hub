import ctypes
from ctypes import wintypes
import sys
from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

from app.config import MOD_NOREPEAT, VK_MAP, parse_hotkey


WM_HOTKEY = 0x0312
HOTKEY_TOGGLE_ID = 1001
HOTKEY_CANCEL_ID = 1002


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", wintypes.POINT),
    ]


class _HotkeyNativeFilter(QAbstractNativeEventFilter):
    def __init__(self, on_toggle, on_cancel) -> None:
        super().__init__()
        self._on_toggle = on_toggle
        self._on_cancel = on_cancel

    def nativeEventFilter(self, eventType, message):
        if sys.platform == "win32" and eventType in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            try:
                msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_TOGGLE_ID:
                        self._on_toggle()
                        return True, 0
                    if msg.wParam == HOTKEY_CANCEL_ID:
                        self._on_cancel()
                        return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    toggle_triggered = Signal()
    cancel_triggered = Signal()

    def __init__(self, qt_app) -> None:
        super().__init__()
        self._app = qt_app
        self._filter = _HotkeyNativeFilter(
            on_toggle=self.toggle_triggered.emit,
            on_cancel=self.cancel_triggered.emit,
        )
        self._app.installNativeEventFilter(self._filter)
        self._toggle_registered = False
        self._cancel_registered = False

    def register_toggle(self, hotkey_str: str) -> bool:
        self.unregister_toggle()
        if sys.platform != "win32":
            return False
        mods, vk = parse_hotkey(hotkey_str)
        ok = bool(ctypes.windll.user32.RegisterHotKey(None, HOTKEY_TOGGLE_ID, mods, vk))
        self._toggle_registered = ok
        return ok

    def unregister_toggle(self) -> None:
        if sys.platform == "win32" and self._toggle_registered:
            ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_TOGGLE_ID)
            self._toggle_registered = False

    def register_cancel_esc(self) -> bool:
        if sys.platform != "win32" or self._cancel_registered:
            return False
        ok = bool(
            ctypes.windll.user32.RegisterHotKey(
                None, HOTKEY_CANCEL_ID, MOD_NOREPEAT, VK_MAP["esc"]
            )
        )
        self._cancel_registered = ok
        return ok

    def unregister_cancel_esc(self) -> None:
        if sys.platform == "win32" and self._cancel_registered:
            ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_CANCEL_ID)
            self._cancel_registered = False

    def cleanup(self) -> None:
        self.unregister_cancel_esc()
        self.unregister_toggle()
        self._app.removeNativeEventFilter(self._filter)
