from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def _make_tray_icon(recording: bool = False) -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)

    bg = QColor("#EF4444") if recording else QColor("#0EA5E9")
    p.setBrush(bg)
    p.setPen(Qt.NoPen)
    p.drawEllipse(4, 4, 56, 56)

    p.setBrush(QColor("#FFFFFF"))
    p.drawRoundedRect(25, 14, 14, 24, 7, 7)
    p.drawRect(30, 39, 4, 8)
    p.drawRoundedRect(22, 46, 20, 4, 2, 2)
    p.end()
    return QIcon(pix)


class VoiceHubTray(QSystemTrayIcon):
    toggle_requested = Signal()
    processing_mode_changed = Signal(str)
    provider_changed = Signal(str)
    profile_changed = Signal(str)
    delivery_changed = Signal(str)
    open_settings_requested = Signal()
    quit_requested = Signal()

    def __init__(
        self,
        provider: str,
        profile: str,
        delivery_mode: str,
        processing_mode: str = "server",
        parent=None,
    ) -> None:
        super().__init__(_make_tray_icon(False), parent)
        self.setToolTip("Voice Hub — Голосовая диктовка")
        self._idle_icon = _make_tray_icon(False)
        self._rec_icon = _make_tray_icon(True)

        menu = QMenu()
        self._toggle_act = QAction("Начать запись", menu)
        self._toggle_act.triggered.connect(self.toggle_requested.emit)
        menu.addAction(self._toggle_act)
        menu.addSeparator()

        # Processing location submenu
        mode_menu = menu.addMenu("Где обрабатывать")
        self._mode_group = QActionGroup(mode_menu)
        self._mode_actions: dict[str, QAction] = {}
        for key, title in [
            ("server", "На сервере (Voice Hub Server)"),
            ("local", "Локально на ПК (GigaAM-Dev, $0)"),
        ]:
            act = QAction(title, mode_menu, checkable=True)
            act.setChecked(processing_mode == key)
            act.triggered.connect(lambda checked, k=key: checked and self.processing_mode_changed.emit(k))
            self._mode_group.addAction(act)
            mode_menu.addAction(act)
            self._mode_actions[key] = act

        # Provider submenu
        prov_menu = menu.addMenu("Движок STT")
        self._prov_group = QActionGroup(prov_menu)
        self._prov_actions: dict[str, QAction] = {}
        for key, title in [
            ("gigaam", "GigaAM-Dev (локальный IT, $0)"),
            ("tinyasr", "tinyasr (локальный, $0)"),
            ("groq", "Groq Cloud (Whisper Turbo)"),
        ]:
            act = QAction(title, prov_menu, checkable=True)
            act.setChecked(provider == key)
            act.triggered.connect(lambda checked, k=key: checked and self.provider_changed.emit(k))
            self._prov_group.addAction(act)
            prov_menu.addAction(act)
            self._prov_actions[key] = act

        # Delivery mode submenu
        deliv_menu = menu.addMenu("Режим печати")
        self._deliv_group = QActionGroup(deliv_menu)
        self._deliv_actions: dict[str, QAction] = {}
        for key, title in [
            ("live_replace", "Живая печать + уточнение"),
            ("phrases", "Надёжный (фразами в конце)"),
        ]:
            act = QAction(title, deliv_menu, checkable=True)
            act.setChecked(delivery_mode == key)
            act.triggered.connect(lambda checked, k=key: checked and self.delivery_changed.emit(k))
            self._deliv_group.addAction(act)
            deliv_menu.addAction(act)
            self._deliv_actions[key] = act

        # Profile submenu
        prof_menu = menu.addMenu("Обработка текста")
        self._prof_group = QActionGroup(prof_menu)
        self._prof_actions: dict[str, QAction] = {}
        for key, title in [
            ("raw", "Как есть (точный STT)"),
            ("chat", "Чат (убрать паразиты)"),
            ("clean", "Аккуратный текст"),
        ]:
            act = QAction(title, prof_menu, checkable=True)
            act.setChecked(profile == key)
            act.triggered.connect(lambda checked, k=key: checked and self.profile_changed.emit(k))
            self._prof_group.addAction(act)
            prof_menu.addAction(act)
            self._prof_actions[key] = act

        menu.addSeparator()
        settings_act = QAction("Настройки и история…", menu)
        settings_act.triggered.connect(self.open_settings_requested.emit)
        menu.addAction(settings_act)

        quit_act = QAction("Выход", menu)
        quit_act.triggered.connect(self.quit_requested.emit)
        menu.addAction(quit_act)

        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.DoubleClick:
            self.open_settings_requested.emit()

    def set_recording(self, recording: bool) -> None:
        self.setIcon(self._rec_icon if recording else self._idle_icon)
        self._toggle_act.setText("Остановить запись" if recording else "Начать запись")

    def sync_choices(
        self,
        provider: str,
        profile: str,
        delivery_mode: str,
        processing_mode: str | None = None,
    ) -> None:
        if processing_mode and processing_mode in self._mode_actions:
            self._mode_actions[processing_mode].setChecked(True)
        if provider in self._prov_actions:
            self._prov_actions[provider].setChecked(True)
        if profile in self._prof_actions:
            self._prof_actions[profile].setChecked(True)
        if delivery_mode in self._deliv_actions:
            self._deliv_actions[delivery_mode].setChecked(True)
