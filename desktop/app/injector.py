import ctypes
from ctypes import wintypes
import re
import sys
import time
from typing import Callable, Protocol


INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_BACK = 0x08
VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_MENU = 0x12
VK_V = 0x56
LONG_TEXT_CLIPBOARD_THRESHOLD = 40


class ClipboardProtocol(Protocol):
    def get_text(self) -> str: ...
    def set_text(self, value: str) -> None: ...


class QtClipboardAdapter:
    def __init__(self, qt_clipboard) -> None:
        self._cb = qt_clipboard

    def get_text(self) -> str:
        return self._cb.text() or ""

    def set_text(self, value: str) -> None:
        self._cb.setText(value)


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


def _win_foreground_hwnd() -> int:
    if sys.platform != "win32":
        return 0
    return int(ctypes.windll.user32.GetForegroundWindow())


def _win_modifiers_pressed() -> bool:
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    for vk in (VK_CONTROL, VK_SHIFT, VK_MENU, 0x5B, 0x5C):
        if user32.GetAsyncKeyState(vk) & 0x8000:
            return True
    return False


def _win_send_inputs(items: list[_INPUT]) -> None:
    if sys.platform != "win32" or not items:
        return
    arr = (_INPUT * len(items))(*items)
    ctypes.windll.user32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))


def _win_send_unicode(text: str) -> None:
    if not text:
        return
    inputs: list[_INPUT] = []
    # Encode UTF-16LE so surrogate pairs (emoji, etc.) become two UTF-16 code units.
    raw = text.encode("utf-16-le")
    for i in range(0, len(raw), 2):
        code_unit = int.from_bytes(raw[i : i + 2], "little")
        inputs.append(_INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(0, code_unit, KEYEVENTF_UNICODE, 0, 0)))
        inputs.append(
            _INPUT(
                type=INPUT_KEYBOARD,
                ki=_KEYBDINPUT(0, code_unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0),
            )
        )
    # Send in batches of 40 INPUT events (20 UTF-16 code units) with 1 ms pause
    # so long texts do not overflow target app input queues.
    batch_size = 40
    for start in range(0, len(inputs), batch_size):
        _win_send_inputs(inputs[start : start + batch_size])
        if start + batch_size < len(inputs):
            time.sleep(0.001)


def _win_send_backspaces(count: int, delay_sec: float = 0.003) -> None:
    if count <= 0:
        return
    for _ in range(count):
        pair = [
            _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(VK_BACK, 0, 0, 0, 0)),
            _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(VK_BACK, 0, KEYEVENTF_KEYUP, 0, 0)),
        ]
        _win_send_inputs(pair)
        if delay_sec > 0:
            time.sleep(delay_sec)


def _flush_qt_events() -> None:
    try:
        from PySide6.QtCore import QCoreApplication

        app = QCoreApplication.instance()
        if app is not None:
            app.processEvents()
    except Exception:
        pass


def _win_paste_text(text: str, clipboard: ClipboardProtocol | None) -> None:
    if clipboard is None:
        _win_send_unicode(text)
        return
    prev = clipboard.get_text()
    clipboard.set_text(text)
    _flush_qt_events()
    time.sleep(0.06)
    ctrl_v = [
        _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(VK_CONTROL, 0, 0, 0, 0)),
        _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(VK_V, 0, 0, 0, 0)),
        _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(VK_V, 0, KEYEVENTF_KEYUP, 0, 0)),
        _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0, 0)),
    ]
    _win_send_inputs(ctrl_v)
    time.sleep(0.22)
    clipboard.set_text(prev)
    _flush_qt_events()


def sanitize_text_for_typing(text: str) -> str:
    # Never send raw Enter into chat apps like Telegram/Discord.
    return re.sub(r"[\r\n]+", " ", text or "")


class TextInjector:
    def __init__(
        self,
        foreground_hwnd_fn: Callable[[], int] | None = None,
        modifiers_pressed_fn: Callable[[], bool] | None = None,
        send_unicode_fn: Callable[[str], None] | None = None,
        send_backspaces_fn: Callable[[int], None] | None = None,
        paste_text_fn: Callable[[str, ClipboardProtocol | None], None] | None = None,
        clipboard: ClipboardProtocol | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        modifier_wait_timeout_sec: float = 0.4,
    ) -> None:
        self._fg_hwnd = foreground_hwnd_fn or _win_foreground_hwnd
        self._mods_pressed = modifiers_pressed_fn or _win_modifiers_pressed
        self._send_unicode = send_unicode_fn or _win_send_unicode
        self._send_backspaces = send_backspaces_fn or _win_send_backspaces
        self._paste_text = paste_text_fn or _win_paste_text
        self._clipboard = clipboard
        self._sleep = sleep_fn
        self._modifier_wait_timeout = modifier_wait_timeout_sec

    def current_hwnd(self) -> int:
        return self._fg_hwnd()

    def _can_inject(self, expected_hwnd: int | None) -> bool:
        if expected_hwnd is not None and expected_hwnd != 0:
            if self._fg_hwnd() != expected_hwnd:
                return False
        deadline = time.monotonic() + self._modifier_wait_timeout
        while self._mods_pressed():
            if time.monotonic() >= deadline:
                return False
            self._sleep(0.02)
        return True

    def type_text(self, text: str, expected_hwnd: int | None = None) -> bool:
        safe = sanitize_text_for_typing(text)
        if not safe:
            return True
        if not self._can_inject(expected_hwnd):
            return False
        if len(safe) > LONG_TEXT_CLIPBOARD_THRESHOLD:
            self._paste_text(safe, self._clipboard)
        else:
            self._send_unicode(safe)
        return True

    def replace_last(self, replace_chars: int, new_text: str, expected_hwnd: int | None = None) -> bool:
        safe = sanitize_text_for_typing(new_text)
        if not self._can_inject(expected_hwnd):
            return False
        if replace_chars > 0:
            self._send_backspaces(replace_chars)
        if safe:
            if len(safe) > LONG_TEXT_CLIPBOARD_THRESHOLD:
                self._paste_text(safe, self._clipboard)
            else:
                self._send_unicode(safe)
        return True
