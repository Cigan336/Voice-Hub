from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QWidget


class _WaveformBars(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(78, 28)
        self._bars = [0.14] * 13
        self._target = 0.0
        self._phase = 0.0
        self._mode = "recording"

    def set_level(self, level: float) -> None:
        self._target = max(0.0, min(1.0, float(level)))

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.update()

    def tick(self) -> None:
        self._phase += 0.24
        n = len(self._bars)
        mid = (n - 1) / 2.0
        for i in range(n):
            dist = abs(i - mid) / mid
            wave = 0.5 + 0.5 * abs(((i * 0.7 + self._phase) % 2.0) - 1.0)
            if self._mode == "finalizing":
                goal = 0.22 + 0.45 * (0.5 + 0.5 * ((i + int(self._phase * 3)) % 3 == 0))
            elif self._mode == "fallback":
                goal = 0.15
            else:
                goal = 0.14 + self._target * (1.0 - 0.45 * dist) * (0.55 + 0.45 * wave)
            self._bars[i] = self._bars[i] * 0.68 + goal * 0.32
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        bar_w = 3.2
        gap = 2.8
        total_w = len(self._bars) * bar_w + (len(self._bars) - 1) * gap
        start_x = (self.width() - total_w) / 2.0
        cy = self.height() / 2.0

        if self._mode == "finalizing":
            c1, c2 = QColor("#F59E0B"), QColor("#FBBF24")
        elif self._mode == "fallback":
            c1, c2 = QColor("#F43F5E"), QColor("#FB7185")
        else:
            c1, c2 = QColor("#38BDF8"), QColor("#34D399")

        grad = QLinearGradient(0, 0, self.width(), 0)
        grad.setColorAt(0.0, c1)
        grad.setColorAt(1.0, c2)
        painter.setBrush(grad)
        painter.setPen(Qt.NoPen)

        for idx, val in enumerate(self._bars):
            h = max(4.0, min(self.height() - 4.0, val * (self.height() - 4.0)))
            x = start_x + idx * (bar_w + gap)
            y = cy - h / 2.0
            painter.drawRoundedRect(QRectF(x, y, bar_w, h), 1.6, 1.6)


class OverlayPill(QWidget):
    copy_requested = Signal(str)

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)

        self._mode = "idle"
        self._fallback_text = ""
        self._pulse = 0.0

        self.setFixedHeight(54)
        self.setMinimumWidth(260)
        self.setMaximumWidth(640)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 8, 16, 8)
        layout.setSpacing(12)

        self._waves = _WaveformBars(self)
        layout.addWidget(self._waves)

        self._label = QLabel("Слушаю…")
        font = QFont("Segoe UI", 10)
        font.setWeight(QFont.Medium)
        self._label.setFont(font)
        self._label.setStyleSheet("color: #F3F4F6; background: transparent;")
        self._label.setMinimumWidth(130)
        self._label.setMaximumWidth(420)
        layout.addWidget(self._label, 1)

        self._copy_btn = QPushButton("Копировать")
        self._copy_btn.setCursor(Qt.PointingHandCursor)
        self._copy_btn.setFocusPolicy(Qt.NoFocus)
        self._copy_btn.setStyleSheet(
            "QPushButton { background: #2563EB; color: white; border: none; border-radius: 10px; padding: 5px 10px; font-weight: 600; }"
            "QPushButton:hover { background: #1D4ED8; }"
        )
        self._copy_btn.clicked.connect(self._handle_copy_click)
        self._copy_btn.hide()
        layout.addWidget(self._copy_btn)

        self._close_btn = QPushButton("✕")
        self._close_btn.setFixedSize(26, 26)
        self._close_btn.setCursor(Qt.PointingHandCursor)
        self._close_btn.setFocusPolicy(Qt.NoFocus)
        self._close_btn.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.10); color: #E5E7EB; border: none; border-radius: 13px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.20); }"
        )
        self._close_btn.clicked.connect(self.hide_pill)
        self._close_btn.hide()
        layout.addWidget(self._close_btn)

        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._on_tick)

        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(180)
        self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._fade_anim.finished.connect(self._on_fade_finished)

        self._auto_hide_timer = QTimer(self)
        self._auto_hide_timer.setSingleShot(True)
        self._auto_hide_timer.timeout.connect(self.hide_pill)

        self.resize(280, 54)

    def _on_tick(self) -> None:
        self._pulse = (self._pulse + 0.05) % 6.283
        self._waves.tick()
        self.update()

    def _reposition(self) -> None:
        self.adjustSize()
        target_w = max(270, min(620, self.sizeHint().width()))
        self.resize(target_w, 54)
        screen = QApplication.primaryScreen()
        if not screen:
            return
        avail = screen.availableGeometry()
        x = avail.x() + (avail.width() - self.width()) // 2
        y = avail.y() + avail.height() - self.height() - 28
        self.move(x, y)

    def _fade_in(self) -> None:
        self._fade_anim.stop()
        self.setWindowOpacity(0.0)
        self.show()
        self._reposition()
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.start()

    def _on_fade_finished(self) -> None:
        if self.windowOpacity() <= 0.02:
            self._anim_timer.stop()
            self.hide()

    def show_recording(self) -> None:
        self._auto_hide_timer.stop()
        self._mode = "recording"
        self._fallback_text = ""
        self._waves.set_mode("recording")
        self._copy_btn.hide()
        self._close_btn.hide()
        self._label.setText("Слушаю… (Esc — отмена)")
        self._anim_timer.start()
        self._fade_in()

    def show_finalizing(self) -> None:
        self._mode = "finalizing"
        self._waves.set_mode("finalizing")
        if self._label.text().startswith("Слушаю"):
            self._label.setText("Уточняю текст…")
        self._reposition()

    def set_level(self, level: float) -> None:
        self._waves.set_level(level)

    def set_partial(self, text: str) -> None:
        if not text:
            return
        display = text if len(text) <= 58 else "…" + text[-57:]
        self._label.setText(display)
        self._reposition()

    def show_fallback(self, text: str, reason: str = "") -> None:
        self._mode = "fallback"
        self._waves.set_mode("fallback")
        self._fallback_text = text
        if text:
            self._label.setText(reason or "Нажмите «Копировать»")
            self._copy_btn.show()
        else:
            self._label.setText(reason or "Ошибка распознавания")
            self._copy_btn.hide()
        self._close_btn.show()
        self._anim_timer.start()
        if not self.isVisible():
            self._fade_in()
        else:
            self._reposition()
        self._auto_hide_timer.start(10000)

    def hide_pill(self) -> None:
        self._auto_hide_timer.stop()
        if not self.isVisible():
            self._anim_timer.stop()
            return
        self._fade_anim.stop()
        self._fade_anim.setStartValue(self.windowOpacity())
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _handle_copy_click(self) -> None:
        if self._fallback_text:
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(self._fallback_text)
            self.copy_requested.emit(self._fallback_text)
        self.hide_pill()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        rect = QRectF(2.0, 2.0, self.width() - 4.0, self.height() - 4.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 25.0, 25.0)

        painter.fillPath(path, QColor(18, 20, 28, 238))

        if self._mode == "finalizing":
            c1, c2 = QColor("#F59E0B"), QColor("#FDE68A")
        elif self._mode == "fallback":
            c1, c2 = QColor("#F43F5E"), QColor("#FB7185")
        else:
            c1, c2 = QColor("#38BDF8"), QColor("#34D399")

        border_grad = QLinearGradient(0, 0, self.width(), self.height())
        border_grad.setColorAt(0.0, c1)
        border_grad.setColorAt(1.0, c2)
        painter.setPen(QPen(border_grad, 1.8))
        painter.drawPath(path)
