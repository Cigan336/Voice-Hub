from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from app.audio import list_input_devices
from app.config import AppConfig
from app.history import HistoryStore


def _dict_to_lines(data: dict[str, str]) -> str:
    return "\n".join(f"{k} = {v}" for k, v in data.items())


def _lines_to_dict(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in (raw or "").splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip():
            out[k.strip()] = v.strip()
    return out


class SettingsWindow(QWidget):
    config_saved = Signal(object)

    def __init__(self, config: AppConfig, history: HistoryStore, client) -> None:
        super().__init__()
        self._config = config
        self._history = history
        self._client = client

        self.setWindowTitle("Voice Hub — Настройки и история")
        self.resize(620, 480)
        self._apply_dark_theme()

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        root.addWidget(tabs)

        # Tab 1: Connection & Engine
        conn_tab = QWidget()
        conn_form = QFormLayout(conn_tab)
        self._server_url = QLineEdit(config.server_url)
        self._fallback_url = QLineEdit(config.fallback_server_url)
        self._api_token = QLineEdit(config.api_token)
        self._api_token.setEchoMode(QLineEdit.Password)

        self._processing_mode = QComboBox()
        self._processing_mode.addItem("На сервере (Voice Hub Server)", "server")
        self._processing_mode.addItem("Локально на ПК (GigaAM-Dev, $0)", "local")
        self._processing_mode.setCurrentIndex(max(0, self._processing_mode.findData(config.processing_mode)))

        self._provider = QComboBox()
        self._provider.addItem("GigaAM-Dev (локальный IT, $0)", "gigaam")
        self._provider.addItem("tinyasr (локальный Telegram, $0)", "tinyasr")
        self._provider.addItem("Groq Cloud (whisper-large-v3-turbo)", "groq")
        self._provider.setCurrentIndex(max(0, self._provider.findData(config.provider)))

        self._profile = QComboBox()
        self._profile.addItem("Как есть (raw)", "raw")
        self._profile.addItem("Чат (очистка паразитов)", "chat")
        self._profile.addItem("Аккуратный текст (clean)", "clean")
        self._profile.setCurrentIndex(max(0, self._profile.findData(config.profile)))

        self._language = QLineEdit(config.language)
        self._language.setPlaceholderText("ru (только русский) или multi (RU+EN)")
        self._language.setToolTip("ru — строго русский (лучше на быстрой речи); multi — RU+EN с подсказками")
        self._prompt = QLineEdit(config.prompt)

        self._llm_enabled_chk = QCheckBox("Включить LLM-очистку после стопа (переписывает напечатанный текст)")
        self._llm_enabled_chk.setChecked(config.llm_cleanup_enabled)
        self._llm_url = QLineEdit(config.llm_base_url)
        self._llm_model = QLineEdit(config.llm_model)
        self._llm_key = QLineEdit(config.llm_api_key)
        self._llm_key.setEchoMode(QLineEdit.Password)

        test_row = QHBoxLayout()
        self._test_btn = QPushButton("Проверить сервер")
        self._test_btn.clicked.connect(self._check_server)
        self._test_status = QLabel("Статус не проверен")
        test_row.addWidget(self._test_btn)
        test_row.addWidget(self._test_status, 1)

        conn_form.addRow("Основной URL сервера:", self._server_url)
        conn_form.addRow("Резервный URL (LAN):", self._fallback_url)
        conn_form.addRow("Bearer Token:", self._api_token)
        conn_form.addRow("Где обрабатывать:", self._processing_mode)
        conn_form.addRow("Движок STT (сервер):", self._provider)
        conn_form.addRow("Профиль текста:", self._profile)
        conn_form.addRow("Язык:", self._language)
        conn_form.addRow("Подсказка терминов:", self._prompt)
        conn_form.addRow("", self._llm_enabled_chk)
        conn_form.addRow("LLM Base URL:", self._llm_url)
        conn_form.addRow("LLM Model:", self._llm_model)
        conn_form.addRow("LLM API Key:", self._llm_key)
        conn_form.addRow("Проверка связи:", test_row)
        tabs.addTab(conn_tab, "Подключение")

        # Tab 2: Hotkey, Input & Audio
        input_tab = QWidget()
        input_form = QFormLayout(input_tab)
        self._hotkey = QLineEdit(config.hotkey)
        self._delivery = QComboBox()
        self._delivery.addItem("Живая печать в курсор + уточнение (live_replace)", "live_replace")
        self._delivery.addItem("Надёжный — фразами после стопа (phrases)", "phrases")
        self._delivery.setCurrentIndex(max(0, self._delivery.findData(config.delivery_mode)))

        self._mic_combo = QComboBox()
        self._mic_combo.addItem("Системный по умолчанию", None)
        for idx, name in list_input_devices():
            self._mic_combo.addItem(f"[{idx}] {name}", idx)
        mic_pos = self._mic_combo.findData(config.microphone_index)
        if mic_pos >= 0:
            self._mic_combo.setCurrentIndex(mic_pos)

        self._sounds_chk = QCheckBox("Тихие звуки старт / стоп / отмена")
        self._sounds_chk.setChecked(config.sounds_enabled)

        input_form.addRow("Toggle-хоткей:", self._hotkey)
        input_form.addRow("Режим печати:", self._delivery)
        input_form.addRow("Микрофон:", self._mic_combo)
        input_form.addRow("", self._sounds_chk)
        tabs.addTab(input_tab, "Ввод и звук")

        # Tab 3: Dictionary & Snippets
        dict_tab = QWidget()
        dict_layout = QVBoxLayout(dict_tab)
        dict_layout.addWidget(QLabel("Словарь замен (формат: что_исправить = как_писать):"))
        self._dict_edit = QTextEdit(_dict_to_lines(config.dictionary))
        dict_layout.addWidget(self._dict_edit)
        dict_layout.addWidget(QLabel("Сниппеты (например: мой сервер = 10.0.0.1):"))
        self._snippets_edit = QTextEdit(_dict_to_lines(config.snippets))
        dict_layout.addWidget(self._snippets_edit)
        tabs.addTab(dict_tab, "Словарь и сниппеты")

        # Tab 4: History
        hist_tab = QWidget()
        hist_layout = QVBoxLayout(hist_tab)
        self._hist_list = QListWidget()
        self._hist_list.itemDoubleClicked.connect(self._copy_history_item)
        hist_layout.addWidget(self._hist_list)
        hist_btns = QHBoxLayout()
        copy_btn = QPushButton("Скопировать выбранное")
        copy_btn.clicked.connect(self._copy_selected_history)
        refresh_btn = QPushButton("Обновить")
        refresh_btn.clicked.connect(self.refresh_history)
        clear_btn = QPushButton("Очистить")
        clear_btn.clicked.connect(self._clear_history)
        hist_btns.addWidget(copy_btn)
        hist_btns.addWidget(refresh_btn)
        hist_btns.addStretch(1)
        hist_btns.addWidget(clear_btn)
        hist_layout.addLayout(hist_btns)
        tabs.addTab(hist_tab, "История")

        # Bottom Save / Close
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        save_btn = QPushButton("Сохранить настройки")
        save_btn.clicked.connect(self._save)
        close_btn = QPushButton("Скрыть")
        close_btn.clicked.connect(self.hide)
        bottom.addWidget(save_btn)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

        self.refresh_history()

    def _apply_dark_theme(self) -> None:
        self.setStyleSheet(
            """
            QWidget { background-color: #11131A; color: #E5E7EB; font-family: 'Segoe UI'; font-size: 10pt; }
            QLineEdit, QTextEdit, QComboBox, QListWidget {
                background-color: #1A1D27; border: 1px solid #2C3242; border-radius: 6px; padding: 6px; color: #F3F4F6;
            }
            QPushButton {
                background-color: #2563EB; color: white; border: none; border-radius: 6px; padding: 7px 14px; font-weight: 600;
            }
            QPushButton:hover { background-color: #1D4ED8; }
            QTabBar::tab { background: #1A1D27; padding: 8px 14px; margin-right: 4px; border-top-left-radius: 6px; border-top-right-radius: 6px; }
            QTabBar::tab:selected { background: #2563EB; color: white; }
            """
        )

    def _check_server(self) -> None:
        url = self._server_url.text().strip()
        ok, payload = self._client.check_health(url)
        if not ok and self._fallback_url.text().strip():
            ok, payload = self._client.check_health(self._fallback_url.text().strip())
        if ok and isinstance(payload, dict):
            engines = []
            if payload.get("gigaam_configured"):
                engines.append("GigaAM-Dev")
            if payload.get("tinyasr_configured"):
                engines.append("tinyasr")
            suffix = f" ({' + '.join(engines)})" if engines else ""
            self._test_status.setText(f"OK · {payload.get('model', 'ready')}{suffix}")
            self._test_status.setStyleSheet("color: #34D399; font-weight: 600;")
        else:
            self._test_status.setText(f"Ошибка: {payload}")
            self._test_status.setStyleSheet("color: #F87171;")

    def refresh_history(self) -> None:
        self._hist_list.clear()
        for entry in self._history.list_recent(limit=100):
            item = QListWidgetItem(f"[{entry.created_at} · {entry.provider}/{entry.profile}]\n{entry.text}")
            item.setData(Qt.UserRole, entry.text)
            self._hist_list.addItem(item)

    def _copy_history_item(self, item: QListWidgetItem) -> None:
        text = item.data(Qt.UserRole)
        if text:
            QApplication.clipboard().setText(text)

    def _copy_selected_history(self) -> None:
        item = self._hist_list.currentItem()
        if item:
            self._copy_history_item(item)

    def _clear_history(self) -> None:
        self._history.clear()
        self.refresh_history()

    def _save(self) -> None:
        self._config.server_url = self._server_url.text().strip()
        self._config.fallback_server_url = self._fallback_url.text().strip()
        self._config.api_token = self._api_token.text().strip()
        self._config.processing_mode = str(self._processing_mode.currentData())
        self._config.provider = str(self._provider.currentData())
        self._config.profile = str(self._profile.currentData())
        self._config.language = self._language.text().strip() or "ru"
        self._config.prompt = self._prompt.text().strip()
        self._config.llm_cleanup_enabled = self._llm_enabled_chk.isChecked()
        self._config.llm_base_url = self._llm_url.text().strip() or "https://openrouter.ai/api/v1"
        self._config.llm_model = self._llm_model.text().strip() or "openrouter/free"
        self._config.llm_api_key = self._llm_key.text().strip()
        self._config.hotkey = self._hotkey.text().strip() or "ctrl+shift+space"
        self._config.delivery_mode = str(self._delivery.currentData())
        self._config.microphone_index = self._mic_combo.currentData()
        self._config.sounds_enabled = self._sounds_chk.isChecked()
        self._config.dictionary = _lines_to_dict(self._dict_edit.toPlainText())
        self._config.snippets = _lines_to_dict(self._snippets_edit.toPlainText())
        self._config.save()
        self.config_saved.emit(self._config)
        QMessageBox.information(self, "Voice Hub", "Настройки сохранены.")
