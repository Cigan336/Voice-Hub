use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

pub const MOD_ALT: u32 = 0x0001;
pub const MOD_CONTROL: u32 = 0x0002;
pub const MOD_SHIFT: u32 = 0x0004;
pub const MOD_WIN: u32 = 0x0008;
pub const MOD_NOREPEAT: u32 = 0x4000;

fn lookup_vk(part: &str) -> Option<u32> {
    match part {
        "space" => Some(0x20),
        "tab" => Some(0x09),
        "enter" => Some(0x0D),
        "esc" | "escape" => Some(0x1B),
        "backspace" => Some(0x08),
        "insert" => Some(0x2D),
        "delete" => Some(0x2E),
        "home" => Some(0x24),
        "end" => Some(0x23),
        "pgup" => Some(0x21),
        "pgdn" => Some(0x22),
        "pause" => Some(0x13),
        "caps" | "capslock" => Some(0x14),
        "scrolllock" => Some(0x91),
        "numlock" => Some(0x90),
        "`" | "grave" => Some(0xC0),
        _ => {
            if let Some(num_str) = part.strip_prefix('f') {
                if let Ok(n) = num_str.parse::<u32>() {
                    if (1..=24).contains(&n) {
                        return Some(0x6F + n);
                    }
                }
            }
            let mut chars = part.chars();
            if let (Some(ch), None) = (chars.next(), chars.next()) {
                if ch.is_ascii_lowercase() || ch.is_ascii_digit() {
                    return Some(ch.to_ascii_uppercase() as u32);
                }
            }
            None
        }
    }
}

/// Parse hotkey strings like `"ctrl+shift+space"` into `(win32_modifiers, virtual_key)`.
pub fn parse_hotkey(hotkey_str: &str) -> Result<(u32, u32), String> {
    let parts: Vec<String> = hotkey_str
        .split('+')
        .map(|p| p.trim().to_ascii_lowercase())
        .filter(|p| !p.is_empty())
        .collect();
    if parts.is_empty() {
        return Err("Empty hotkey string".to_string());
    }

    let mut mods = MOD_NOREPEAT;
    let mut vk: Option<u32> = None;

    for part in parts {
        match part.as_str() {
            "ctrl" | "control" => mods |= MOD_CONTROL,
            "shift" => mods |= MOD_SHIFT,
            "alt" => mods |= MOD_ALT,
            "win" | "super" => mods |= MOD_WIN,
            other => {
                if let Some(code) = lookup_vk(other) {
                    vk = Some(code);
                } else {
                    return Err(format!("Unsupported hotkey key: {other}"));
                }
            }
        }
    }

    let Some(code) = vk else {
        return Err(format!("No main key found in hotkey: {hotkey_str}"));
    };
    Ok((mods, code))
}

/// Canonical virtual-key code when the hotkey is a single standalone modifier (e.g. `"alt"`, `"lalt"`).
pub fn parse_single_modifier_vk(hotkey_str: &str) -> Option<u32> {
    let norm = hotkey_str.trim().to_ascii_lowercase();
    if norm.is_empty() || norm.contains('+') {
        return None;
    }
    match norm.as_str() {
        "alt" => Some(0x12),
        "lalt" | "altleft" => Some(0xA4),
        "ralt" | "altright" => Some(0xA5),
        "ctrl" | "control" => Some(0x11),
        "lctrl" | "controlleft" => Some(0xA2),
        "rctrl" | "controlright" => Some(0xA3),
        "shift" => Some(0x10),
        "lshift" | "shiftleft" => Some(0xA0),
        "rshift" | "shiftright" => Some(0xA1),
        "win" | "super" | "lwin" | "metaleft" => Some(0x5B),
        "rwin" | "metaright" => Some(0x5C),
        _ => None,
    }
}

/// Validate either a regular `RegisterHotKey` chord or a standalone modifier hotkey.
pub fn validate_hotkey(hotkey_str: &str) -> Result<(), String> {
    if parse_single_modifier_vk(hotkey_str).is_some() {
        return Ok(());
    }
    parse_hotkey(hotkey_str).map(|_| ())
}

pub fn default_data_dir() -> PathBuf {
    #[cfg(target_os = "windows")]
    {
        if let Some(appdata) = std::env::var_os("APPDATA") {
            if !appdata.is_empty() {
                return PathBuf::from(appdata).join("VoiceHub");
            }
        }
        if let Some(home) = std::env::var_os("USERPROFILE") {
            return PathBuf::from(home).join(".voicehub");
        }
        PathBuf::from(".voicehub")
    }
    #[cfg(not(target_os = "windows"))]
    {
        if let Some(xdg) = std::env::var_os("XDG_CONFIG_HOME") {
            if !xdg.is_empty() {
                return PathBuf::from(xdg).join("voicehub");
            }
        }
        if let Some(home) = std::env::var_os("HOME") {
            return PathBuf::from(home).join(".config").join("voicehub");
        }
        PathBuf::from(".voicehub")
    }
}

fn def_server_url() -> String {
    "http://127.0.0.1:8320".to_string()
}
fn def_hotkey() -> String {
    "ctrl+shift+space".to_string()
}
fn def_paste_last_hotkey() -> String {
    "ctrl+alt+v".to_string()
}
fn def_shortcut_mode() -> String {
    "toggle".to_string()
}
fn def_processing_mode() -> String {
    "local".to_string()
}
fn def_provider() -> String {
    "tinyasr".to_string()
}
fn def_profile() -> String {
    "chat".to_string()
}
fn def_language() -> String {
    "ru".to_string()
}
fn def_delivery_mode() -> String {
    "live_replace".to_string()
}
fn def_true() -> bool {
    true
}
fn def_sound_volume() -> u8 {
    50
}
fn def_overlay_position() -> String {
    "bottom_center".to_string()
}
fn def_overlay_sensitivity() -> u16 {
    200
}
fn def_sound_preset() -> String {
    "soft".to_string()
}
fn def_llm_base_url() -> String {
    "https://openrouter.ai/api/v1".to_string()
}
fn def_llm_model() -> String {
    "openrouter/free".to_string()
}
fn def_prompt() -> String {
    "Docker, FastAPI, Python, Tailscale, Git, GitHub, Telegram, PySide6, Whisper, SQLite, Linux, Windows, \
Kubernetes, Nginx, PostgreSQL, Redis, docker-compose.yml, merge conflict, healthcheck, Gemini"
        .to_string()
}
fn def_dictionary() -> BTreeMap<String, String> {
    [
        ("докер", "Docker"),
        ("фастапи", "FastAPI"),
        ("гитхаб", "GitHub"),
        ("тейлскейл", "Tailscale"),
        ("пайтон", "Python"),
    ]
    .into_iter()
    .map(|(k, v)| (k.to_string(), v.to_string()))
    .collect()
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(default)]
pub struct AppConfig {
    #[serde(default = "def_server_url")]
    pub server_url: String,
    #[serde(default)]
    pub fallback_server_url: String,
    #[serde(default)]
    pub api_token: String,
    #[serde(default = "def_hotkey")]
    pub hotkey: String,
    #[serde(default = "def_shortcut_mode")]
    pub shortcut_mode: String,
    #[serde(default = "def_paste_last_hotkey")]
    pub paste_last_hotkey: String,
    #[serde(default = "def_processing_mode")]
    pub processing_mode: String,
    #[serde(default)]
    pub local_model_path: String,
    #[serde(default = "def_provider")]
    pub provider: String,
    #[serde(default = "def_profile")]
    pub profile: String,
    #[serde(default = "def_language")]
    pub language: String,
    #[serde(default = "def_delivery_mode")]
    pub delivery_mode: String,
    #[serde(default)]
    pub microphone_index: Option<i64>,
    #[serde(default = "def_true")]
    pub sounds_enabled: bool,
    #[serde(default = "def_sound_volume")]
    pub sound_volume: u8,
    #[serde(default = "def_sound_preset")]
    pub sound_preset: String,
    #[serde(default = "def_overlay_position")]
    pub overlay_position: String,
    #[serde(default = "def_overlay_sensitivity")]
    pub overlay_sensitivity: u16,
    #[serde(default)]
    pub launch_at_login: bool,
    #[serde(default)]
    pub groq_fallback_key: String,
    #[serde(default)]
    pub llm_cleanup_enabled: bool,
    #[serde(default = "def_llm_base_url")]
    pub llm_base_url: String,
    #[serde(default)]
    pub llm_api_key: String,
    #[serde(default = "def_llm_model")]
    pub llm_model: String,
    #[serde(default = "def_prompt")]
    pub prompt: String,
    #[serde(default = "def_dictionary")]
    pub dictionary: BTreeMap<String, String>,
    #[serde(default)]
    pub snippets: BTreeMap<String, String>,
}

impl Default for AppConfig {
    fn default() -> Self {
        Self {
            server_url: def_server_url(),
            fallback_server_url: String::new(),
            api_token: String::new(),
            hotkey: def_hotkey(),
            shortcut_mode: def_shortcut_mode(),
            paste_last_hotkey: def_paste_last_hotkey(),
            processing_mode: def_processing_mode(),
            local_model_path: String::new(),
            provider: def_provider(),
            profile: def_profile(),
            language: def_language(),
            delivery_mode: def_delivery_mode(),
            microphone_index: None,
            sounds_enabled: true,
            sound_volume: def_sound_volume(),
            sound_preset: def_sound_preset(),
            overlay_position: def_overlay_position(),
            overlay_sensitivity: def_overlay_sensitivity(),
            launch_at_login: false,
            groq_fallback_key: String::new(),
            llm_cleanup_enabled: false,
            llm_base_url: def_llm_base_url(),
            llm_api_key: String::new(),
            llm_model: def_llm_model(),
            prompt: def_prompt(),
            dictionary: def_dictionary(),
            snippets: BTreeMap::new(),
        }
    }
}

impl AppConfig {
    pub fn default_path() -> PathBuf {
        default_data_dir().join("config.json")
    }

    pub fn load(path: Option<&Path>) -> Self {
        let target = path.map(PathBuf::from).unwrap_or_else(Self::default_path);
        if !target.exists() {
            return Self::default();
        }
        let Ok(raw) = fs::read_to_string(&target) else {
            return Self::default();
        };
        serde_json::from_str(&raw).unwrap_or_default()
    }

    pub fn save(&self, path: Option<&Path>) -> Result<PathBuf, std::io::Error> {
        let target = path.map(PathBuf::from).unwrap_or_else(Self::default_path);
        if let Some(parent) = target.parent() {
            fs::create_dir_all(parent)?;
        }
        let json = serde_json::to_string_pretty(self)
            .map_err(|e| std::io::Error::new(std::io::ErrorKind::InvalidData, e))?;
        fs::write(&target, json)?;
        Ok(target)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_hotkey_modifiers_and_vk() {
        let (mods, vk) = parse_hotkey("ctrl+shift+space").expect("valid hotkey");
        assert_eq!(mods, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT);
        assert_eq!(vk, 0x20);

        let (mods2, vk2) = parse_hotkey("alt+f9").expect("valid f9 hotkey");
        assert_eq!(mods2, MOD_ALT | MOD_NOREPEAT);
        assert_eq!(vk2, 0x78);

        assert!(parse_hotkey("").is_err());
        assert!(parse_hotkey("ctrl+shift").is_err());
        assert!(parse_hotkey("ctrl+unknown_key").is_err());
    }

    #[test]
    fn validates_solo_modifiers_and_single_keys() {
        assert_eq!(parse_single_modifier_vk("alt"), Some(0x12));
        assert_eq!(parse_single_modifier_vk("lalt"), Some(0xA4));
        assert_eq!(parse_single_modifier_vk("ralt"), Some(0xA5));
        assert_eq!(parse_single_modifier_vk("ctrl+alt"), None);
        assert!(validate_hotkey("alt").is_ok());
        assert!(validate_hotkey("lalt").is_ok());
        assert!(validate_hotkey("ralt").is_ok());
        assert!(validate_hotkey("f8").is_ok());
        assert!(validate_hotkey("caps").is_ok());
        assert!(validate_hotkey("").is_err());
    }

    #[test]
    fn config_v1_compat_and_roundtrip() {
        let tmp =
            std::env::temp_dir().join(format!("voicehub_cfg_test_{}.json", std::process::id()));
        let _ = fs::remove_file(&tmp);

        // Load v1 Python config.json missing v2 fields
        let v1_json = r#"{
          "server_url": "http://127.0.0.1:8320",
          "hotkey": "ctrl+o",
          "processing_mode": "local",
          "provider": "gigaam"
        }"#;
        fs::write(&tmp, v1_json).unwrap();
        let loaded = AppConfig::load(Some(&tmp));
        assert_eq!(loaded.hotkey, "ctrl+o");
        assert_eq!(loaded.provider, "gigaam");
        assert_eq!(loaded.shortcut_mode, "toggle");
        assert_eq!(loaded.paste_last_hotkey, "ctrl+alt+v");
        assert_eq!(loaded.sound_volume, 50);
        assert_eq!(loaded.sound_preset, "soft");
        assert_eq!(loaded.overlay_position, "bottom_center");
        assert_eq!(loaded.overlay_sensitivity, 200);

        let mut cfg = AppConfig::default();
        cfg.shortcut_mode = "hold".to_string();
        cfg.sound_volume = 80;
        cfg.sound_preset = "chime".to_string();
        cfg.overlay_position = "top_right".to_string();
        cfg.overlay_sensitivity = 300;
        cfg.snippets.insert("мой сервер".into(), "10.0.0.1".into());
        cfg.save(Some(&tmp)).unwrap();

        let reloaded = AppConfig::load(Some(&tmp));
        assert_eq!(reloaded.shortcut_mode, "hold");
        assert_eq!(reloaded.sound_volume, 80);
        assert_eq!(reloaded.sound_preset, "chime");
        assert_eq!(reloaded.overlay_position, "top_right");
        assert_eq!(reloaded.overlay_sensitivity, 300);
        assert_eq!(
            reloaded.snippets.get("мой сервер").map(String::as_str),
            Some("10.0.0.1")
        );

        let _ = fs::remove_file(&tmp);
    }
}
