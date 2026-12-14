from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path


MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_MAP: dict[str, int] = {
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "backspace": 0x08,
    "insert": 0x2D,
    "delete": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pgup": 0x21,
    "pgdn": 0x22,
    "pause": 0x13,
    "caps": 0x14,
    "`": 0xC0,
    "grave": 0xC0,
}
for i in range(1, 13):
    VK_MAP[f"f{i}"] = 0x6F + i
for ch in "abcdefghijklmnopqrstuvwxyz0123456789":
    VK_MAP[ch] = ord(ch.upper())


def parse_hotkey(hotkey_str: str) -> tuple[int, int]:
    parts = [p.strip().lower() for p in (hotkey_str or "").split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty hotkey string")

    mods = MOD_NOREPEAT
    vk: int | None = None
    for part in parts:
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part == "alt":
            mods |= MOD_ALT
        elif part in ("win", "super"):
            mods |= MOD_WIN
        elif part in VK_MAP:
            vk = VK_MAP[part]
        else:
            raise ValueError(f"Unsupported hotkey key: {part}")

    if vk is None:
        raise ValueError(f"No main key found in hotkey: {hotkey_str}")
    return mods, vk


def default_data_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "VoiceHub"
    return Path.home() / ".voicehub"


@dataclass
class AppConfig:
    server_url: str = "http://127.0.0.1:8320"
    fallback_server_url: str = ""
    api_token: str = ""
    hotkey: str = "ctrl+shift+space"
    processing_mode: str = "local"
    local_model_path: str = ""
    provider: str = "gigaam"
    profile: str = "chat"
    language: str = "ru"
    delivery_mode: str = "live_replace"
    microphone_index: int | None = None
    sounds_enabled: bool = True
    groq_fallback_key: str = ""
    llm_cleanup_enabled: bool = False
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_api_key: str = ""
    llm_model: str = "openrouter/free"
    prompt: str = (
        "Docker, FastAPI, Python, Tailscale, Git, GitHub, Telegram, PySide6, Whisper, SQLite, Linux, Windows, "
        "Kubernetes, Nginx, PostgreSQL, Redis, docker-compose.yml, merge conflict, healthcheck, Gemini"
    )
    dictionary: dict[str, str] = field(
        default_factory=lambda: {
            "докер": "Docker",
            "фастапи": "FastAPI",
            "гитхаб": "GitHub",
            "тейлскейл": "Tailscale",
            "пайтон": "Python",
        }
    )
    snippets: dict[str, str] = field(default_factory=dict)

    @classmethod
    def default_path(cls) -> Path:
        return default_data_dir() / "config.json"

    @classmethod
    def load(cls, path: Path | None = None) -> "AppConfig":
        target = path or cls.default_path()
        if not target.exists():
            return cls()
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return cls()
        defaults = asdict(cls())
        for k, v in data.items():
            if k in defaults:
                defaults[k] = v
        return cls(**defaults)

    def save(self, path: Path | None = None) -> Path:
        target = path or self.default_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return target
