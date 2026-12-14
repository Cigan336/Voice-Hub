<div align="center">

# Voice Hub

<img src="./assets/preview.png" alt="Voice Hub — локальная голосовая диктовка на Rust + Tauri v2 с плавающей пилюлькой" width="820">

<p>
  <img src="./assets/badges/windows.svg" height="28" alt="Desktop: Windows">
  <img src="./assets/badges/docker.svg" height="28" alt="Server: Linux / Docker">
  <img src="./assets/badges/stt.svg" height="28" alt="STT: GigaAM-Dev + tinyasr">
  <a href="./LICENSE"><img src="./assets/badges/license.svg" height="28" alt="License: MIT"></a>
</p>

</div>

| **Локальная голосовая диктовка на Rust + Tauri v2 и сервер распознавания речи без облаков и подписок.** Нажал хоткей — надиктовал мысль или промпт с IT-терминами, текст сразу напечатался в активное окно. |
|---|

## Стек v2.0

| Desktop (`apps/desktop`) | Движки STT (`voicehub-stt`) | Системный слой (`voicehub-platform`) | Сервер (`server/`, Docker) |
|---|---|---|---|
| **Rust + Tauri v2** (~22 МБ бинарник) | **tinyasr** Zipformer + Silero VAD (~32 МБ) | **cpal** 16 kHz mono + 5 звуковых пресетов | **FastAPI** Uvicorn |
| **Чистый 4-вкладочный UI** без Python/`.bat` | **GigaAM-Dev / 10K** (`transcribe.cpp`, ~243 МБ) | **Глобальные хоткеи** `Toggle` / `Hold` и solo-клавиши | **Docker** multi-stage |
| **SQLite-история** и менеджер моделей | **Фонетический матчер** (проверен [`rust-anything`](https://github.com/erkamyaman/rust-anything)) | **SendInput** / `wtype` · `xdotool` · пилюля на активном экране | **ffmpeg** · `POST /v1/transcribe` · `WS /v1/stream` |

## Как это устроено

Voice Hub v2 переписан на **Rust + Tauri v2** (оригинальное ядро постобработки, конфига и истории портировано и сверено с Python через [`erkamyaman/rust-anything`](https://github.com/erkamyaman/rust-anything) — **1064/1064** кейсов совпали, фонетический матчер ускорился до **8.2×**):

1. **Desktop-приложение (`apps/desktop`):** работает полностью **локально на CPU** без Python и `.venv`:
   - **По умолчанию (`tinyasr`):** лёгкая потоковая модель из Telegram (~32 МБ), печатает распознанные фразы сразу по ходу речи в активное окно.
   - **`GigaAM-Dev` / `GigaAM-Dev-10K` / свой `.gguf`:** скачивается с Hugging Face прямо из вкладки «Модели» с прогресс-баром (~243 МБ, MIT).
   - **Интерактивный UI:** биндер клавиш нажатием (включая одиночные клавиши и модификаторы вроде `lalt`), режимы `Toggle` / `Hold`, повторная вставка последнего текста (`ctrl+alt+v`), выбор звука активации и чувствительности анимации, 6 позиций компактной плавающей пилюли на активном мониторе, кликабельный fallback для копирования и поиск по SQLite-истории (`%APPDATA%\VoiceHub\history.db`).
   - При желании в «Основных настройках» можно переключиться на удалённый сервер (`server/`).
2. **Сервер (`server/`):** лёгкий Docker-контейнер на базе FastAPI с локальными CPU-движками (`GigaAM-Dev` и `tinyasr`), декодированием `OGG/MP3/MP4/WAV` через `ffmpeg`, WebSocket-стримингом и опциональным подключением облачных API или Telegram-ботов.

```mermaid
flowchart LR
    U["Пользователь (хоткей / solo-Alt)"] -->|cpal 16 kHz| D["Voice Hub v2 (Rust + Tauri v2)"]
    D -->|По умолчанию: стриминг ~32 МБ| T["tinyasr (Zipformer + Silero VAD)"]
    D -->|Точный режим: 243 МБ GGUF| G["GigaAM-Dev (transcribe.cpp CPU)"]
    D -->|Опционально: HTTP| S["Voice Hub Server (Docker :8320)"]
    B["Telegram-бот / скрипты"] -->|POST /v1/transcribe| S
    T --> P["voicehub-postprocess (словарь + фонетический матчер)"]
    G --> P
    P --> I["Печать в активное окно (SendInput / Ctrl+V / fallback-пилюля)"]
```

## Установка и запуск

### Вариант 1: Desktop-приложение v2 (Windows / Linux)

- **Готовая сборка:** скачайте установщик или бинарник из раздела **[GitHub Releases](https://github.com/Cigan336/Voice-Hub/releases)** (`.exe` / `.msi` для Windows, `.deb` / `.AppImage` для Linux — собираются автоматически в GitHub Actions).
- **Сборка из исходников (требуется Rust 1.85+ и системные зависимости Tauri v2):**

```powershell
git clone https://github.com/Cigan336/Voice-Hub.git
cd Voice-Hub
cargo build --release -p voicehub-desktop
.\target\release\voicehub-desktop.exe
```

- **Хоткей по умолчанию:** `Ctrl+Shift+Space` (можно переназначить в настройках на любую комбинацию или одиночную клавишу/модификатор; `Esc` отменяет запись).
- **Повторная вставка последнего текста:** `Ctrl+Alt+V`.
- **Данные на ПК:** `%APPDATA%\VoiceHub\` (`config.json`, `history.db`, `models\`) на Windows или `~/.config/voicehub/` на Linux.

### Вариант 2: Сервер в Docker (Linux)

Требуются **Docker**, **Docker Compose** и `curl`. Скрипт скачает веса `GigaAM-Dev-Q8_0.gguf` в `server/models/`, сгенерирует случайный `API_TOKEN` в `server/.env`, соберёт библиотеки `tinyasr` + `transcribe.cpp` и проверит `/health`:

```bash
git clone https://github.com/Cigan336/Voice-Hub.git
cd Voice-Hub
./install-server.sh
```

> [!NOTE]
> В `server/compose.yaml` по умолчанию задан лимит `1024m` RAM и `2.0` CPU — в простое и под нагрузкой локальных моделей сервер укладывается в ~100–350 МБ оперативной памяти.

<details>
<summary>Legacy-клиент v1 на Python + PySide6 (desktop/)</summary>

Оригинальный Python-клиент версии `1.0.0` сохранён в каталоге `desktop/` и больше не развивается, но при необходимости всё ещё ставится и запускается скриптом `.\install.ps1` и `.\desktop\start.bat`.

</details>

## Ограничения

- **Статус Linux:** сборки `.deb` / `.AppImage` и workspace-тесты на Ubuntu настроены в GitHub Actions ([`.github/workflows/ci.yml`](./.github/workflows/ci.yml), [`.github/workflows/release.yml`](./.github/workflows/release.yml)), но живая проверка десктопа выполнялась на Windows. На Linux для автоввода текста нужны установленные `wtype` (Wayland) или `xdotool` (X11), а глобальные хоткеи на Linux пока не перехватываются фоновым демоном (запись можно запускать кнопкой «Тест записи»).
- **Браузеры / Electron на Windows:** при смене окна, элемента фокуса или потере Win32-каретки оверлей показывает красную кликабельную пилюлю для копирования. Внутри одной вкладки браузера снятие фокуса на уровне DOM без изменения Win32 `hwndFocus` не всегда отслеживается — в любом случае текст всегда сохраняется во вкладке «История» и доступен по `Ctrl+Alt+V`.
- **Сервер (`server/`):** стабильно работает на Linux в Docker; при подключении десктопа к удалённому серверу локально выбранные `GigaAM-Dev 10K` / `custom` автоматически маппятся на серверный провайдер `gigaam`.

## Подробности

<details>
<summary>Структура репозитория</summary>

```text
Voice-Hub/
├── .github/workflows/
│   ├── ci.yml              # Проверка форматирования и cargo test на Windows & Linux
│   └── release.yml         # Сборка .exe/.msi и .deb/.AppImage при пуше тега v*
├── apps/desktop/           # Десктоп-клиент v2.0 на Rust + Tauri v2
│   ├── src-tauri/          # Трей, горячие клавиши, оверлей, менеджер моделей, STT-воркеры
│   └── ui/                 # 4-вкладочный UI и минималистичная пилюля overlay.html
├── crates/
│   ├── voicehub-core/      # Конфигурация (совместимость v1/v2) и SQLite-история
│   ├── voicehub-postprocess/ # Детерминированная очистка и фонетический матчер IT-терминов
│   ├── voicehub-stt/       # Нативные tinyasr + transcribe-cpp (GigaAM) + загрузчик + HTTP-клиент
│   └── voicehub-platform/  # cpal, 5 пресетов звука, хоткеи, SendInput/wtype, окна, автозапуск
├── rust/postprocess-rs/    # PyO3-мост и отчёт эквивалентности rust-anything (1064/1064)
├── desktop/                # Legacy Windows-клиент v1 на Python + PySide6
├── server/                 # Headless FastAPI-сервер для Docker
├── assets/                 # Локальные SVG-плашки и превью интерфейса
├── scripts/                # Генератор SVG-бейджей и preview.png
├── CHANGELOG.md            # История изменений v1.0.0 -> v2.0.0
├── install.ps1             # Установка legacy Python-клиента v1
├── install-server.sh       # Установка сервера в Docker одной командой
└── LICENSE                 # MIT
```

</details>

<details>
<summary>API-эндпоинты сервера</summary>

- `GET /health` — проверка готовности без токена (показывает загруженные локальные движки и конфигурацию).
- `GET /v1/models` — список доступных провайдеров (`gigaam`, `tinyasr`, `groq`, `deepgram`) и профилей (`raw`, `chat`, `clean`).
- `POST /v1/transcribe` — распознавание аудиофайла (`WAV`, `OGG`, `MP3`, `MP4`, `FLAC`) с выбором `provider`, `profile`, `language`, `dictionary`, `snippets`.
- `WS /v1/stream` — потоковое распознавание PCM16 `16 kHz mono` (`start` -> бинарные фреймы -> `stop` / `cancel`).

Все маршруты `/v1/*` требуют заголовок `Authorization: Bearer <API_TOKEN>`.

</details>

<details>
<summary>Запуск автотестов (Rust + Python)</summary>

```powershell
# Весь Rust workspace (ядро, STT, платформенный слой, постобработка)
cargo test --workspace

# Legacy Python-тесты сервера и v1-клиента (раздельные процессы)
.\.venv\Scripts\python.exe -m pytest server/tests -v
.\.venv\Scripts\python.exe -m pytest desktop/tests -v
```

</details>

## На чём основано и благодарности

Проект собран вокруг открытых моделей, библиотек и инструментов:

- **[alesha-pro/GigaAM-Dev-GGUF](https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF)** (MIT) — веса GigaAM v4, дообученные на синтетике под IT-термины и русские падежи (по замерам автора: 211/293 на IT-подкастах против 75/293 у стоковой v4 и 32/293 у v3). Автор обучения: канал **[fuckup_files](https://t.me/fuckup_files)**, модель изначально делалась для проекта **[Hex](https://github.com/anomalyco/hex)**.
- **[dkaraush/tinyasr](https://github.com/dkaraush/tinyasr)** — быстрая Rust-библиотека на Zipformer + Silero VAD для локального потокового распознавания речи на устройстве.
- **[handy-computer/transcribe.cpp](https://github.com/handy-computer/transcribe.cpp)** — C++/Rust-рантайм для запуска GGUF-моделей GigaAM локально на CPU/GPU.
- **[erkamyaman/rust-anything](https://github.com/erkamyaman/rust-anything)** — инструмент поэтапного переписывания и проверки эквивалентности кода на Rust.

> [!TIP]
> **Альтернатива без настройки:** если вам не нужен свой Docker-сервер, API для Telegram-бота или встроенный `tinyasr`, можно просто скачать готовое приложение **[Hex](https://github.com/anomalyco/hex)** и подключить туда дообученную модель **[GigaAM-Dev-Q8_0.gguf](https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF)** командой `hex model import --name 'GigaAM-Dev' GigaAM-Dev-Q8_0.gguf` — этого вполне достаточно для повседневной голосовой диктовки. Однако более легковесный tinyasr распознаёт текст так же довольно точно.

## Лицензия

[MIT](./LICENSE) — можно свободно использовать, форкать и дорабатывать под себя.
