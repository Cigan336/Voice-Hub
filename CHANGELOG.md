# Changelog

Все заметные изменения проекта документируются в этом файле.
Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).

## [2.0.0] — 2026-12-14

Переписывание десктоп-клиента на **Rust + Tauri v2** с поэтапной верификацией ядра против оригинального Python-кода через [`rust-anything`](https://github.com/erkamyaman/rust-anything).

### Добавлено и изменено
- **Этап 0:** Подготовка ветки `feat/rust-rewrite`, установка `rustc 1.100.1` и `rust-anything v6.0.0`, аудит `rust-anything analyze`.
- **Этап 1 (ядро `voicehub-postprocess` + `voicehub-core`):**
  - Портированы детерминированная очистка текста и русский фонетический матчер IT-терминов в `crates/voicehub-postprocess` (`fancy-regex` + `regex` + точный порт `difflib.SequenceMatcher::ratio()`).
  - Пройден полный аудит `rust-anything gate` через PyO3-мост `rust/postprocess-rs`: **1064/1064** записанных кейсов совпали (0% fallback), **115** свежих и **200** возмущённых входов прошли проверку, ускорение `phonetic_key` в **3.3x** и `apply_phonetic_glossary` в **8.2x** (отчёт в `rust/postprocess-rs/report/REPORT.md`).
  - Портированы `AppConfig` (с обратной совместимостью `config.json` v1 и полями v2: `shortcut_mode`, `paste_last_hotkey`, `sound_volume`, `sound_preset`, `overlay_position`, `overlay_sensitivity`, `launch_at_login`), парсер хоткеев (`parse_hotkey`, `parse_single_modifier_vk`, `validate_hotkey`) и SQLite-хранилище `HistoryStore` (с поиском и совместимостью схемы `history.db`) в `crates/voicehub-core`.
- **Этап 2 (нативный STT `crates/voicehub-stt`):**
  - Подключён нативный Rust-движок **`dkaraush/tinyasr`** (пословный стриминг Zipformer + Silero VAD, ~32 МБ) с автоочисткой и фонетическим матчером IT-терминов на `Partial` и `Commit`.
  - Подключён **`handy-computer/transcribe.cpp`** (`transcribe-cpp 0.6.0`, CPU memory-mapped) для запуска `GigaAM-Dev-Q8_0.gguf`, `GigaAM-Dev-10K-Q8_0.gguf` и любых пользовательских `.gguf`-моделей.
  - Реализованы потоковый менеджер/загрузчик моделей (`models.rs` с распаковкой `.gz` и атомарной заменой `.part`) и HTTP-клиент к `server/` (`remote.rs`).
- **Этап 3 (кроссплатформенный системный слой `crates/voicehub-platform`):**
  - `audio.rs`: захват микрофона через `cpal` с потоковым даунмиксом и ресемплингом в `16 kHz mono f32` + расчёт RMS-уровня для анимации волны.
  - `sounds.rs`: синтез звуковых сигналов старт/стоп/отмена с 5 пресетами (`soft`, `chime`, `pop`, `synth`, `deep`), громкостью `0–100%` и отсечкой коротких нажатий `<300 мс`.
  - `hotkeys.rs`: глобальные хоткеи `Toggle` и `Hold`, поддержка одиночных клавиш и одиночных модификаторов (`lalt`/`ralt`/`ctrl`/`shift`/`win`), комбинация `PasteLast` и нормализатор `format_hotkey_combo`.
  - `injector.rs`, `window.rs` и `autostart.rs`: гибридная вставка текста (`SendInput` / буфер обмена на Windows, `wtype` / `xdotool` на Linux) с проверкой окна/фокуса/каретки и блокировки ввода, позиционирование оверлея на активном мониторе без перехвата фокуса (`WS_EX_NOACTIVATE`) и нативное скрытие окна, автозапуск с системой.
- **Этап 4 (десктоп-приложение на Tauri v2 `apps/desktop`):**
  - Нативный бинарник `voicehub-desktop.exe` (~22.0 МБ без моделей и без Python/venv/`.bat`), системный трей, автоскрытие главного окна в трей.
  - Чистый графитовый UI без лишних рудиментов (4 вкладки: Основное, Модели, Словарь, История): интерактивный биндер клавиш (сочетания и одиночные клавиши/модификаторы), выбор режима `Toggle` / `Hold`, выбор звука активации и громкости `0–100%` с превью, настройка положения пилюли и чувствительности анимации (`50–400%`), менеджер моделей (`tinyasr`, `GigaAM-Dev`, `GigaAM-Dev 10K`, свой `.gguf`) с прогресс-баром, поиск по SQLite-истории, нормализация провайдера при работе через удалённый сервер.
  - Минималистичная прозрачная пилюля `overlay.html` с анимацией в стиле Hex Voice (HiDPI 13-полосная волна, неоновое свечение), потоковой печатью `tinyasr` сразу в точку ввода и кликабельной красной fallback-пилюлей для быстрого копирования при потере фокуса.
- **Этап 5 (CI/CD и документация релиза):**
  - Добавлены GitHub Actions workflows: [`.github/workflows/ci.yml`](.github/workflows/ci.yml) (проверка форматирования и `cargo test --workspace` на Windows и Linux) и [`.github/workflows/release.yml`](.github/workflows/release.yml) (автосборка `.exe`/`.msi` для Windows и `.deb`/`.AppImage` для Linux в черновик GitHub Release).
  - Обновлён `README.md` под архитектуру v2.0.0.

## [1.0.0] — 2026-12-14

Первый публичный релиз на ветке `main` (Python + PySide6 + FastAPI Docker).

### Добавлено
- Десктоп-клиент для Windows (`desktop/`): глобальный Toggle-хоткей, плавающая пилюлька `OverlayPill`, гибридная вставка текста (`SendInput` / буфер обмена), локальный запуск `GigaAM-Dev-Q8_0.gguf` на CPU (~0.66 с) с автозагрузкой с Hugging Face.
- Docker-сервер (`server/`): FastAPI (`POST /v1/transcribe`, `WS /v1/stream`), нативные `GigaAM-Dev` + `tinyasr`, фонетический матчер IT-терминов, опциональный fallback на Groq / Deepgram.
- Скрипты установки одной командой (`install.ps1` и `install-server.sh`), локальные SVG-бейджи, превью интерфейса и лицензия MIT.
