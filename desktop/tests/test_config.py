from pathlib import Path

from app.config import AppConfig, parse_hotkey


def test_config_defaults_and_roundtrip(tmp_path: Path):
    cfg_path = tmp_path / "config.json"
    cfg = AppConfig.load(cfg_path)
    assert cfg.server_url == "http://127.0.0.1:8320"
    assert cfg.fallback_server_url == ""
    assert cfg.hotkey == "ctrl+shift+space"
    assert cfg.processing_mode == "local"
    assert cfg.provider == "gigaam"
    assert cfg.language == "ru"
    assert cfg.profile == "chat"
    assert cfg.delivery_mode == "live_replace"
    assert cfg.sounds_enabled is True
    assert isinstance(cfg.dictionary, dict)
    assert isinstance(cfg.snippets, dict)

    cfg.provider = "groq"
    cfg.dictionary["докер"] = "Docker"
    cfg.snippets["мой сервер"] = "127.0.0.1"
    cfg.save(cfg_path)

    reloaded = AppConfig.load(cfg_path)
    assert reloaded.provider == "groq"
    assert reloaded.dictionary["докер"] == "Docker"
    assert reloaded.snippets["мой сервер"] == "127.0.0.1"


def test_parse_hotkey_modifiers_and_vk():
    mods, vk = parse_hotkey("ctrl+shift+space")
    # MOD_CONTROL (0x0002) | MOD_SHIFT (0x0004) | MOD_NOREPEAT (0x4000)
    assert mods == (0x0002 | 0x0004 | 0x4000)
    assert vk == 0x20

    mods2, vk2 = parse_hotkey("alt+f9")
    assert mods2 == (0x0001 | 0x4000)
    assert vk2 == 0x78
