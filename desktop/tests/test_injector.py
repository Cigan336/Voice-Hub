from app.injector import TextInjector, sanitize_text_for_typing


class FakeClipboard:
    def __init__(self, initial: str = "старый буфер"):
        self.text = initial

    def get_text(self) -> str:
        return self.text

    def set_text(self, value: str) -> None:
        self.text = value


def test_sanitize_text_replaces_newlines_with_spaces():
    assert sanitize_text_for_typing("привет\r\nмир\nкак дела") == "привет мир как дела"


def test_injector_uses_unicode_sendinput_for_short_text():
    sent_unicode = []
    pastes = []
    clipboard = FakeClipboard()

    injector = TextInjector(
        foreground_hwnd_fn=lambda: 101,
        modifiers_pressed_fn=lambda: False,
        send_unicode_fn=sent_unicode.append,
        send_backspaces_fn=lambda n: None,
        paste_text_fn=lambda text, cb: pastes.append(text),
        clipboard=clipboard,
        sleep_fn=lambda _: None,
    )

    ok = injector.type_text("Привет, Docker!", expected_hwnd=101)
    assert ok is True
    assert sent_unicode == ["Привет, Docker!"]
    assert pastes == []


def test_injector_uses_clipboard_hybrid_for_long_text_and_restores_clipboard():
    sent_unicode = []
    pastes = []
    clipboard = FakeClipboard("важный текст в буфере")

    def fake_paste(text: str, cb: FakeClipboard) -> None:
        old = cb.get_text()
        cb.set_text(text)
        pastes.append(text)
        cb.set_text(old)

    injector = TextInjector(
        foreground_hwnd_fn=lambda: 101,
        modifiers_pressed_fn=lambda: False,
        send_unicode_fn=sent_unicode.append,
        send_backspaces_fn=lambda n: None,
        paste_text_fn=fake_paste,
        clipboard=clipboard,
        sleep_fn=lambda _: None,
    )

    long_text = "Это достаточно длинное предложение, которое длиннее сорока символов точно."
    ok = injector.type_text(long_text, expected_hwnd=101)
    assert ok is True
    assert sent_unicode == []
    assert pastes == [long_text]
    assert clipboard.text == "важный текст в буфере"


def test_injector_aborts_on_hwnd_mismatch():
    sent_unicode = []
    backspaces = []

    injector = TextInjector(
        foreground_hwnd_fn=lambda: 999,
        modifiers_pressed_fn=lambda: False,
        send_unicode_fn=sent_unicode.append,
        send_backspaces_fn=backspaces.append,
        paste_text_fn=lambda *_: None,
        clipboard=FakeClipboard(),
        sleep_fn=lambda _: None,
    )

    assert injector.type_text("тест", expected_hwnd=101) is False
    assert injector.replace_last(5, "новое", expected_hwnd=101) is False
    assert sent_unicode == []
    assert backspaces == []


def test_injector_waits_for_modifiers_before_backspace_and_type():
    states = iter([True, True, False])
    backspaces = []
    sent_unicode = []

    injector = TextInjector(
        foreground_hwnd_fn=lambda: 101,
        modifiers_pressed_fn=lambda: next(states, False),
        send_unicode_fn=sent_unicode.append,
        send_backspaces_fn=backspaces.append,
        paste_text_fn=lambda *_: None,
        clipboard=FakeClipboard(),
        sleep_fn=lambda _: None,
        modifier_wait_timeout_sec=0.5,
    )

    ok = injector.replace_last(6, "Привет", expected_hwnd=101)
    assert ok is True
    assert backspaces == [6]
    assert sent_unicode == ["Привет"]
