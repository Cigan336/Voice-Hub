# Changelog

Все заметные изменения проекта документируются в этом файле.
Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).

## [Unreleased] — v2.0.0 (переписывание на Rust + Tauri v2)

Миграция ведётся поэтапно в ветке `feat/rust-rewrite` с проверкой эквивалентности ядра против оригинального Python-кода через [`rust-anything`](https://github.com/erkamyaman/rust-anything).

### Выполнено
- **Этап 0:** Подготовка ветки `feat/rust-rewrite`, установка `rustc 1.100.1` и `rust-anything v6.0.0`, аудит `rust-anything analyze`.
- **Этап 1 (ядро `voicehub-postprocess` + `voicehub-core`):**
  - Портированы детерминированная очистка текста и русский фонетический матчер IT-терминов в `crates/voicehub-postprocess` (`fancy-regex` + `regex` + точный порт `difflib.SequenceMatcher::ratio()`).
  - Пройден полный аудит `rust-anything gate` через PyO3-мост `rust/postprocess-rs`: **1064/1064** записанных кейсов совпали (0% fallback), **115** свежих и **200** возмущённых входов прошли проверку, ускорение `phonetic_key` в **3.3x** и `apply_phonetic_glossary` в **8.2x** (отчёт в `rust/postprocess-rs/report/REPORT.md`).
  - Портированы `AppConfig` (с обратной совместимостью `config.json` v1 и новыми полями v2: `shortcut_mode`, `paste_last_hotkey`, `sound_volume`, `launch_at_login`), парсер хоткеев `parse_hotkey` и SQLite-хранилище `HistoryStore` (с поиском и совместимостью схемы `history.db`) в `crates/voicehub-core`.
- **Этап 2 (нативный STT `crates/voicehub-stt`):**
  - Подключён нативный Rust-движок **`dkaraush/tinyasr`** (пословный стриминг Zipformer + Silero VAD, ~32 МБ) с автоочисткой и фонетическим матчером IT-терминов на `Partial` и `Commit`.
  - Подключён **`handy-computer/transcribe.cpp`** (`transcribe-cpp 0.6.0`, CPU memory-mapped) для запуска `GigaAM-Dev-Q8_0.gguf`, `GigaAM-Dev-10K-Q8_0.gguf` и любых пользовательских `.gguf`-моделей.
  - Реализованы потоковый менеджер/загрузчик моделей (`models.rs` с распаковкой `.gz` и атомарной заменой `.part`) и HTTP-клиент к `server/` (`remote.rs`).
- **Этап 3 (кроссплатформенный системный слой `crates/voicehub-platform`):**
  - `audio.rs`: захват микрофона через `cpal` с потоковым даунмиксом и ресемплингом в `16 kHz mono f32` + расчёт RMS-уровня для анимации волны.
  - `sounds.rs`: мягкий синтез тонов старт/стоп/отмена с регулировкой громкости `0–100%` и отсечкой коротких нажатий `<300 мс`.
  - `hotkeys.rs`: глобальные хоткеи `Toggle` и `Hold` (удержание клавиши), отдельная комбинация `PasteLast` и нормализатор `format_hotkey_combo` для интерактивного биндера в UI.
  - `injector.rs` и `autostart.rs`: гибридная вставка текста (`SendInput` / буфер обмена на Windows, `wtype` / `xdotool` на Linux) и автозапуск с системой (реестр Windows / `.desktop` на Linux).
- **Этап 4 (десктоп-приложение на Tauri v2 `apps/desktop`):**
  - Единый нативный бинарник `voicehub-desktop.exe` (~21.9 МБ без моделей и без Python/venv/`.bat`), системный трей, автоскрытие главного окна в трей.
  - Чистый графитовый UI без лишних рудиментов (4 вкладки: Основное, Модели, Словарь, История): интерактивный биндер клавиш (нажал кнопку → нажал сочетание), выбор режима `Toggle` / `Hold`, ползунок громкости звуков `0–100%` с превью, менеджер моделей (`tinyasr`, `GigaAM-Dev`, `GigaAM-Dev 10K`, свой `.gguf`) с прогресс-баром скачивания, поиск по SQLite-истории.
  - Прозрачная плавающая пилюлька `overlay.html` с 13-полосной волной 60 FPS, живым стримингом текста `tinyasr` и кнопкой «Копировать» при fallback.

### Планируется далее
- **Этап 5:** GitHub Actions для сборки установщиков Windows (`.exe`) и Linux (`.deb`/`.AppImage`), обновление `README.md`.

## [1.0.0] — 2026-12-14

Первый публичный релиз на ветке `main` (Python + PySide6 + FastAPI Docker).

### Добавлено
- Десктоп-клиент для Windows (`desktop/`): глобальный Toggle-хоткей, плавающая пилюлька `OverlayPill`, гибридная вставка текста (`SendInput` / буфер обмена), локальный запуск `GigaAM-Dev-Q8_0.gguf` на CPU (~0.66 с) с автозагрузкой с Hugging Face.
- Docker-сервер (`server/`): FastAPI (`POST /v1/transcribe`, `WS /v1/stream`), нативные `GigaAM-Dev` + `tinyasr`, фонетический матчер IT-терминов, опциональный fallback на Groq / Deepgram.
- Скрипты установки одной командой (`install.ps1` и `install-server.sh`), локальные SVG-бейджи, превью интерфейса и лицензия MIT.
