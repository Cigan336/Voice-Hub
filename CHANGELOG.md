# Changelog

Все заметные изменения проекта документируются в этом файле.
Формат основан на [Keep a Changelog](https://keepachangelog.com/ru/1.1.0/).

## [Unreleased] — v2.0.0 (переписывание на Rust + Tauri v2)

Миграция ведётся поэтапно в ветке `feat/rust-rewrite` с проверкой эквивалентности ядра против оригинального Python-кода через [`rust-anything`](https://github.com/erkamyaman/rust-anything).

### Планируется и в работе
- **Этап 0:** Подготовка ветки `feat/rust-rewrite`, установка Rust (`1.100.1`) и `rust-anything v6.0.0`, первичный аудит `rust-anything analyze`.
- **Этап 1:** Перенос и верификация ядра `crates/voicehub-core` (`postprocess`, `phonetic`, `AppConfig`, SQLite `HistoryStore`).
- **Этап 2:** Нативный STT-крейт `crates/voicehub-stt` (`tinyasr` из коробки + `transcribe-cpp` для `GigaAM-Dev` и кастомных `.gguf`).
- **Этап 3:** Кроссплатформенный системный слой (Windows + Linux X11/Wayland, `cpal`-звуки с громкостью, интерактивные хоткеи Hold/Tap).
- **Этап 4:** Десктоп-интерфейс на Tauri v2 + автосборка `.exe` / `.deb` / `.AppImage` в GitHub Actions.

## [1.0.0] — 2026-12-14

Первый публичный релиз на ветке `main` (Python + PySide6 + FastAPI Docker).

### Добавлено
- Десктоп-клиент для Windows (`desktop/`): глобальный Toggle-хоткей, плавающая пилюлька `OverlayPill`, гибридная вставка текста (`SendInput` / буфер обмена), локальный запуск `GigaAM-Dev-Q8_0.gguf` на CPU (~0.66 с) с автозагрузкой с Hugging Face.
- Docker-сервер (`server/`): FastAPI (`POST /v1/transcribe`, `WS /v1/stream`), нативные `GigaAM-Dev` + `tinyasr`, фонетический матчер IT-терминов, опциональный fallback на Groq / Deepgram.
- Скрипты установки одной командой (`install.ps1` и `install-server.sh`), локальные SVG-бейджи, превью интерфейса и лицензия MIT.
