use std::path::PathBuf;
use std::sync::atomic::Ordering;
use std::thread;

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager, State};
use voicehub_core::config::AppConfig;
use voicehub_core::history::HistoryEntry;
use voicehub_platform::audio::{InputDeviceInfo, list_input_devices};
use voicehub_platform::autostart::{is_autostart_enabled, set_autostart};
use voicehub_platform::hotkeys::format_hotkey_combo;
use voicehub_platform::injector::copy_to_clipboard;
use voicehub_platform::sounds::{SoundKind, SoundPreset, play_sound_with_preset_async};
use voicehub_stt::models::{
    ModelDescriptor, default_models_dir, ensure_gigaam_model, ensure_tinyasr_models, list_models,
};
use voicehub_stt::remote::RemoteServerClient;

use crate::state::{AppState, register_hotkeys_from_config, toggle_dictation};

#[derive(Debug, Clone, Serialize)]
pub struct ModelProgressPayload {
    pub id: String,
    pub file: String,
    pub downloaded: u64,
    pub total: Option<u64>,
}

#[tauri::command]
pub fn get_config(state: State<'_, AppState>) -> AppConfig {
    let mut cfg = state
        .config
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .clone();
    cfg.launch_at_login = is_autostart_enabled("VoiceHub");
    cfg
}

#[tauri::command]
pub fn save_config(
    app: AppHandle,
    state: State<'_, AppState>,
    new_config: AppConfig,
) -> Result<AppConfig, String> {
    new_config.save(None).map_err(|e| e.to_string())?;

    if let Ok(exe_path) = std::env::current_exe() {
        let _ = set_autostart("VoiceHub", &exe_path, new_config.launch_at_login);
    }

    register_hotkeys_from_config(&app, &new_config)?;

    let mut guard = state.config.lock().unwrap_or_else(|e| e.into_inner());
    *guard = new_config.clone();
    Ok(new_config)
}

#[tauri::command]
pub fn format_hotkey(
    ctrl: bool,
    shift: bool,
    alt: bool,
    meta: bool,
    key: String,
) -> Result<String, String> {
    format_hotkey_combo(ctrl, shift, alt, meta, &key).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn list_microphones() -> Result<Vec<InputDeviceInfo>, String> {
    list_input_devices().map_err(|e| e.to_string())
}

#[tauri::command]
pub fn preview_sound(volume: u8, preset: Option<String>) {
    let p = SoundPreset::parse(preset.as_deref().unwrap_or("soft"));
    play_sound_with_preset_async(SoundKind::Start, p, volume);
}

#[tauri::command]
pub fn list_available_models(state: State<'_, AppState>) -> Vec<ModelDescriptor> {
    let custom_path = {
        let cfg = state.config.lock().unwrap_or_else(|e| e.into_inner());
        if cfg.local_model_path.trim().is_empty() {
            None
        } else {
            Some(PathBuf::from(cfg.local_model_path.trim()))
        }
    };
    list_models(&default_models_dir(), custom_path.as_deref())
}

#[tauri::command]
pub fn download_model(
    app: AppHandle,
    state: State<'_, AppState>,
    model_id: String,
) -> Result<(), String> {
    if state
        .model_download_busy
        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
        .is_err()
    {
        return Err("Уже идёт загрузка другой модели".to_string());
    }

    let app_bg = app.clone();
    thread::spawn(move || {
        let models_dir = default_models_dir();
        let res = match model_id.as_str() {
            "tinyasr" => ensure_tinyasr_models(
                &models_dir,
                Some(&|file, downloaded, total| {
                    let _ = app_bg.emit(
                        "model:progress",
                        ModelProgressPayload {
                            id: model_id.clone(),
                            file: file.to_string(),
                            downloaded,
                            total,
                        },
                    );
                }),
            )
            .map(|_| ()),
            "gigaam-dev" => ensure_gigaam_model(
                &models_dir,
                false,
                Some(&|downloaded, total| {
                    let _ = app_bg.emit(
                        "model:progress",
                        ModelProgressPayload {
                            id: model_id.clone(),
                            file: "GigaAM-Dev-Q8_0.gguf".to_string(),
                            downloaded,
                            total,
                        },
                    );
                }),
            )
            .map(|_| ()),
            "gigaam-dev-10k" => ensure_gigaam_model(
                &models_dir,
                true,
                Some(&|downloaded, total| {
                    let _ = app_bg.emit(
                        "model:progress",
                        ModelProgressPayload {
                            id: model_id.clone(),
                            file: "GigaAM-Dev-10K-Q8_0.gguf".to_string(),
                            downloaded,
                            total,
                        },
                    );
                }),
            )
            .map(|_| ()),
            other => {
                let st = app_bg.state::<AppState>();
                st.model_download_busy.store(false, Ordering::SeqCst);
                let _ = app_bg.emit("model:error", format!("Неизвестная модель: {other}"));
                return;
            }
        };

        let st = app_bg.state::<AppState>();
        st.model_download_busy.store(false, Ordering::SeqCst);
        match res {
            Ok(()) => {
                let _ = app_bg.emit("model:done", model_id);
            }
            Err(err) => {
                let _ = app_bg.emit("model:error", err.to_string());
            }
        }
    });

    Ok(())
}

#[tauri::command]
pub fn check_remote_server(url: String, token: String) -> Result<serde_json::Value, String> {
    let client = RemoteServerClient::new(&url, &token).map_err(|e| e.to_string())?;
    client.check_health().map_err(|e| e.to_string())
}

#[tauri::command]
pub fn list_history(
    state: State<'_, AppState>,
    query: String,
    limit: usize,
) -> Result<Vec<HistoryEntry>, String> {
    let hist = state.history.lock().unwrap_or_else(|e| e.into_inner());
    hist.search(&query, limit.clamp(1, 500))
        .map_err(|e| e.to_string())
}

#[tauri::command]
pub fn delete_history_item(state: State<'_, AppState>, id: i64) -> Result<(), String> {
    let hist = state.history.lock().unwrap_or_else(|e| e.into_inner());
    hist.delete(id).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn clear_history(state: State<'_, AppState>) -> Result<(), String> {
    let hist = state.history.lock().unwrap_or_else(|e| e.into_inner());
    hist.clear().map_err(|e| e.to_string())
}

#[tauri::command]
pub fn copy_text(text: String) -> Result<(), String> {
    copy_to_clipboard(&text).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn trigger_toggle(app: AppHandle) {
    toggle_dictation(&app);
}

#[tauri::command]
pub fn hide_overlay(app: AppHandle) {
    crate::state::hide_overlay_window(&app);
}
