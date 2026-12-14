<div align="center">

# Voice Hub

<img src="./assets/preview.png" alt="Voice Hub — локальная голосовая диктовка на Windows с плавающей пилюлькой" width="820">

<p>
  <img src="./assets/badges/windows.svg" height="28" alt="Desktop: Windows">
  <img src="./assets/badges/docker.svg" height="28" alt="Server: Linux / Docker">
  <img src="./assets/badges/stt.svg" height="28" alt="STT: GigaAM-Dev + tinyasr">
  <a href="./LICENSE"><img src="./assets/badges/license.svg" height="28" alt="License: MIT"></a>
</p>

</div>

| **Локальная голосовая диктовка и сервер распознавания речи без облаков и подписок.** Нажал хоткей — надиктовал мысль или промпт с IT-терминами, текст сразу напечатался в активное окно. |
|---|

## Стек

| Desktop (Windows) | Сервер (Linux / Docker) | Движки STT | Постобработка |
|---|---|---|---|
| **Python 3.12** PySide6 | **FastAPI** Uvicorn | **GigaAM-Dev** `transcribe.cpp` | **Словарь и сниппеты** |
| **WinAPI** `SendInput` · `RegisterHotKey` | **Docker** multi-stage | **tinyasr** Zipformer2 `int4` | **Фонетический матчер** IT-терминов |
| **sounddevice** SQLite | **ffmpeg** `WS /v1/stream` | **Groq / Deepgram** (опционально) | **LLM-очистка** (выкл. по умолчанию) |

## Как это устроено

Voice Hub состоит из двух независимых частей, которые можно использовать по отдельности или вместе:

1. **Windows-клиент (`desktop/`):** по умолчанию работает полностью **локально на ПК** (`processing_mode="local"`). При первом запуске автоматически скачивает `GigaAM-Dev-Q8_0.gguf` (243 МБ, MIT) с Hugging Face в `%APPDATA%\VoiceHub\models\` и распознаёт речь на CPU (~0.66 с без расхода VRAM). В трее можно в один клик переключиться на удалённый сервер.
2. **Сервер (`server/`):** лёгкий Docker-контейнер на базе FastAPI с двумя локальными CPU-движками (`GigaAM-Dev` и потоковым `tinyasr`), декодированием `OGG/MP3/MP4/WAV` через `ffmpeg`, WebSocket-стримингом и опциональным подключением облачных API или Telegram-ботов.

```mermaid
flowchart LR
    U["Пользователь (Windows)"] -->|Ctrl+Shift+Space| D["Voice Hub Desktop (PySide6)"]
    D -->|Локально по умолчанию| L["LocalGigaAMRunner (CPU, 243 МБ GGUF)"]
    D -->|Режим сервера: HTTP / WS| S["Voice Hub Server (Docker :8320)"]
    B["Telegram-бот / скрипты"] -->|POST /v1/transcribe| S
    S --> G["GigaAM-Dev (transcribe.cpp)"]
    S --> T["tinyasr (Rust Zipformer + Silero VAD)"]
    L --> I["Печать в активное окно (SendInput / Ctrl+V)"]
```

## Установка

### Вариант 1: Windows-клиент (локальная диктовка на ПК)

Требуется **Python 3.12+**. Скрипт создаст `.venv`, установит зависимости и скачает модель [`GigaAM-Dev-Q8_0.gguf`](https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF):

```powershell
git clone https://github.com/Cigan336/Voice-Hub.git
cd Voice-Hub
.\install.ps1
```

Запуск после установки:

```powershell
.\desktop\start.bat
```

- **Хоткей по умолчанию:** `Ctrl+Shift+Space` (повторное нажатие останавливает запись, `Esc` отменяет).
- **Модель на ПК:** `%APPDATA%\VoiceHub\models\GigaAM-Dev-Q8_0.gguf` (можно скачать отдельно командой `python -m app.local_stt --download` или заменить в настройках на расширенную `GigaAM-Dev-10K-Q8_0.gguf` с того же репозитория Hugging Face).
- **Настройки и история:** `%APPDATA%\VoiceHub\config.json` и `history.db`.

### Вариант 2: Сервер в Docker (Linux)

Требуются **Docker**, **Docker Compose** и `curl`. Скрипт скачает веса `GigaAM-Dev-Q8_0.gguf` в `server/models/`, сгенерирует случайный `API_TOKEN` в `server/.env`, соберёт Rust/C++ библиотеки (`tinyasr` и `transcribe.cpp`) и проверит `/health`:

```bash
git clone https://github.com/Cigan336/Voice-Hub.git
cd Voice-Hub
./install-server.sh
```

> [!NOTE]
> В `server/compose.yaml` по умолчанию задан лимит `1024m` RAM и `2.0` CPU — в простое и под нагрузкой локальных моделей сервер укладывается в ~100–350 МБ оперативной памяти.

## Ограничения

- **Desktop-клиент работает только на Windows:** глобальные хоткеи (`RegisterHotKey`), печать в окно (`SendInput` / контроль модификаторов и `target_hwnd`) и системные звуки (`winsound`) написаны на WinAPI. Адаптация десктопа под Linux (X11/Wayland) в этом репозитории не делалась и на живом Linux не проверялась.
- **Сервер (`server/`) работает на Linux в Docker** (также собирается на любом хосте с Docker Engine).
- По умолчанию используется стандартная модель **`GigaAM-Dev-Q8_0.gguf`** (баланс между обычным русским и IT-терминами); при желании можно вручную подставить `GigaAM-Dev-10K-Q8_0.gguf`.

## Подробности

<details>
<summary>Структура репозитория</summary>

```text
Voice-Hub/
├── assets/                 # Локальные SVG-плашки и превью интерфейса
├── desktop/                # Windows-клиент на Python + PySide6
│   ├── app/
│   │   ├── ui/             # Плавающая пилюлька, окно настроек, трей
│   │   ├── config.py       # Конфигурация (%APPDATA%/VoiceHub/config.json)
│   │   ├── local_stt.py    # Локальный раннер GigaAM-Dev + автозагрузка с HF
│   │   ├── hotkey.py       # Глобальные хоткеи (WinAPI RegisterHotKey)
│   │   ├── injector.py     # Гибридная вставка текста (SendInput / Ctrl+V)
│   │   ├── client.py       # Переключатель локального/серверного режима + WS/HTTP
│   │   └── ...
│   ├── tests/              # Юнит-тесты клиента
│   ├── requirements.txt
│   ├── run.py
│   └── start.bat
├── server/                 # Headless FastAPI-сервер для Docker
│   ├── app/
│   │   ├── stt/            # Провайдеры: gigaam, tinyasr, groq, deepgram
│   │   ├── postprocess/    # Словарь, сниппеты, фонетический матчер, LLM-слой
│   │   ├── main.py         # REST API (/health, /v1/models, /v1/transcribe)
│   │   └── streaming.py    # WebSocket /v1/stream
│   ├── tests/              # Юнит-тесты сервера
│   ├── Dockerfile          # Multi-stage сборка tinyasr + transcribe.cpp + ffmpeg
│   ├── compose.yaml
│   └── .env.example
├── scripts/
│   └── generate_assets.py  # Генератор SVG-бейджей и assets/preview.png
├── install.ps1             # Установка одной командой на Windows
├── install-server.sh       # Установка одной командой на Linux/Docker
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
<summary>Запуск автотестов (раздельные процессы)</summary>

```powershell
.\.venv\Scripts\python.exe -m pytest server/tests -v
.\.venv\Scripts\python.exe -m pytest desktop/tests -v
```

</details>

## На чём основано и благодарности

Проект собран вокруг открытых моделей и движков распознавания речи:

- **[alesha-pro/GigaAM-Dev-GGUF](https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF)** (MIT) — веса GigaAM v4, дообученные на синтетике под IT-термины и русские падежи (по замерам автора: 211/293 на IT-подкастах против 75/293 у стоковой v4 и 32/293 у v3). Автор обучения: канал **[fuckup_files](https://t.me/fuckup_files)**, модель изначально делалась для проекта **[Hex](https://github.com/anomalyco/hex)**.
- **[dkaraush/tinyasr](https://github.com/dkaraush/tinyasr)** — быстрая Rust-библиотека на Zipformer + Silero VAD для локального потокового распознавания речи на устройстве.
- **[handy-computer/transcribe.cpp](https://github.com/handy-computer/transcribe.cpp)** — C++/Python-рантайм для запуска GGUF-моделей GigaAM локально на CPU/GPU.

> [!TIP]
> **Альтернатива без установки всего стека:** если вам не нужен свой Docker-сервер, API для Telegram-бота или кастомный Python-клиент, можно просто скачать готовое приложение **[Hex](https://github.com/anomalyco/hex)** и подключить туда дообученную модель **[GigaAM-Dev-Q8_0.gguf](https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF)** командой `hex model import --name 'GigaAM-Dev' GigaAM-Dev-Q8_0.gguf` — этого вполне достаточно для повседневной голосовой диктовки. Однако более легковесный tinyasr распознаёт текст так же довольно точно.

## Лицензия

[MIT](./LICENSE) — можно свободно использовать, форкать и дорабатывать под себя.
