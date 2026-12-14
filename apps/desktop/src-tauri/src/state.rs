use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, mpsc};
use std::thread::{self, JoinHandle};
use std::time::Instant;

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager, PhysicalPosition, PhysicalSize, Position, Size};
use voicehub_core::config::AppConfig;
use voicehub_core::history::HistoryStore;
use voicehub_platform::audio::AudioRecorder;
use voicehub_platform::hotkeys::{HotkeyEvent, HotkeyHandle, ShortcutMode, start_hotkey_listener};
use voicehub_platform::injector::TextInjector;
use voicehub_platform::sounds::{
    SoundKind, SoundPreset, play_sound_with_preset_async, should_play_stop_sound,
};
use voicehub_stt::events::{PostprocessOptions, SttEvent};
use voicehub_stt::gigaam_engine::GigaAmEngine;
use voicehub_stt::models::{
    GIGAAM_DEV_10K_FILENAME, GIGAAM_DEV_FILENAME, TINYASR_MODEL_FILENAME, TINYASR_VAD_FILENAME,
    default_models_dir, ensure_gigaam_model, ensure_tinyasr_models, is_nonempty_file,
};
use voicehub_stt::remote::RemoteServerClient;
use voicehub_stt::tinyasr_engine::TinyAsrEngine;

#[derive(Debug, Clone, Serialize)]
pub struct OverlayPayload {
    pub mode: String,
    pub text: String,
    pub level: f32,
    pub reason: String,
}

pub struct ActiveRecording {
    recorder: AudioRecorder,
    started_at: Instant,
    cancelled: Arc<AtomicBool>,
    audio_tx: Option<mpsc::Sender<Vec<f32>>>,
    worker: Option<JoinHandle<()>>,
}

pub struct AppState {
    pub config: Mutex<AppConfig>,
    pub history: Mutex<HistoryStore>,
    pub tinyasr_cache: Mutex<Option<TinyAsrEngine>>,
    pub gigaam_cache: Mutex<Option<(PathBuf, GigaAmEngine)>>,
    pub active: Mutex<Option<ActiveRecording>>,
    pub hotkey_handle: Mutex<Option<HotkeyHandle>>,
    pub model_download_busy: AtomicBool,
}

impl AppState {
    pub fn initialize() -> Result<Self, String> {
        let cfg = AppConfig::load(None);
        let history = HistoryStore::open(None).map_err(|e| e.to_string())?;
        Ok(Self {
            config: Mutex::new(cfg),
            history: Mutex::new(history),
            tinyasr_cache: Mutex::new(None),
            gigaam_cache: Mutex::new(None),
            active: Mutex::new(None),
            hotkey_handle: Mutex::new(None),
            model_download_busy: AtomicBool::new(false),
        })
    }
}

pub fn emit_overlay(app: &AppHandle, mode: &str, text: &str, level: f32, reason: &str) {
    let payload = OverlayPayload {
        mode: mode.to_string(),
        text: text.to_string(),
        level,
        reason: reason.to_string(),
    };
    let _ = app.emit("overlay:state", payload);
}

pub fn show_overlay_window(app: &AppHandle) {
    show_overlay_window_sized(app, false);
}

fn compute_overlay_origin(
    rect: voicehub_platform::window::MonitorRect,
    win_w: i32,
    win_h: i32,
    margin: i32,
    position: &str,
) -> (i32, i32) {
    let center_x = rect.left + (rect.width - win_w) / 2;
    let right_x = rect.left + rect.width - win_w - margin;
    let left_x = rect.left + margin;
    let top_y = rect.top + margin;
    let bottom_y = rect.top + rect.height - win_h - margin;

    match position.trim().to_ascii_lowercase().as_str() {
        "top_center" => (center_x, top_y),
        "bottom_right" => (right_x, bottom_y),
        "top_right" => (right_x, top_y),
        "bottom_left" => (left_x, bottom_y),
        "top_left" => (left_x, top_y),
        _ => (center_x, bottom_y),
    }
}

pub fn show_overlay_window_sized(app: &AppHandle, wide: bool) {
    let Some(win) = app.get_webview_window("overlay") else {
        return;
    };
    let overlay_pos = {
        let state = app.state::<AppState>();
        let g = state.config.lock().unwrap_or_else(|e| e.into_inner());
        g.overlay_position.clone()
    };

    let scale = win.scale_factor().unwrap_or(1.0);
    let (logical_w, logical_h) = if wide { (360.0, 58.0) } else { (176.0, 56.0) };
    let win_w = (logical_w * scale).round() as i32;
    let win_h = (logical_h * scale).round() as i32;
    let margin = (28.0 * scale).round() as i32;

    if let Some(rect) = voicehub_platform::window::active_monitor_work_area() {
        let (x, y) = compute_overlay_origin(rect, win_w, win_h, margin, &overlay_pos);
        #[cfg(target_os = "windows")]
        if let Ok(hwnd) = win.hwnd() {
            voicehub_platform::window::show_overlay_no_activate(
                hwnd.0 as isize,
                x,
                y,
                win_w,
                win_h,
            );
            return;
        }
        let _ = win.set_size(Size::Physical(PhysicalSize::new(
            win_w as u32,
            win_h as u32,
        )));
        let _ = win.set_position(Position::Physical(PhysicalPosition::new(x, y)));
        let _ = win.show();
        return;
    }

    if let Ok(Some(monitor)) = win.current_monitor().or_else(|_| win.primary_monitor()) {
        let mon_pos = monitor.position();
        let mon_size = monitor.size();
        let rect = voicehub_platform::window::MonitorRect {
            left: mon_pos.x,
            top: mon_pos.y,
            width: mon_size.width as i32,
            height: mon_size.height as i32,
        };
        let (x, y) = compute_overlay_origin(rect, win_w, win_h, margin, &overlay_pos);
        let _ = win.set_size(Size::Physical(PhysicalSize::new(
            win_w as u32,
            win_h as u32,
        )));
        let _ = win.set_position(Position::Physical(PhysicalPosition::new(x, y)));
    }
    let _ = win.show();
}

pub fn hide_overlay_window(app: &AppHandle) {
    emit_overlay(app, "idle", "", 0.0, "");
    if let Some(win) = app.get_webview_window("overlay") {
        #[cfg(target_os = "windows")]
        if let Ok(hwnd) = win.hwnd() {
            voicehub_platform::window::hide_overlay_native(hwnd.0 as isize);
        }
        let _ = win.hide();
    }
}

pub fn register_hotkeys_from_config(app: &AppHandle, cfg: &AppConfig) -> Result<(), String> {
    let state = app.state::<AppState>();
    let mut slot = state
        .hotkey_handle
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    if let Some(mut prev) = slot.take() {
        prev.stop();
    }

    let mode = ShortcutMode::parse(&cfg.shortcut_mode);
    let app_cb = app.clone();
    let handle =
        start_hotkey_listener(
            &cfg.hotkey,
            &cfg.paste_last_hotkey,
            mode,
            move |event| match event {
                HotkeyEvent::Toggle => toggle_dictation(&app_cb),
                HotkeyEvent::Start => start_recording(&app_cb),
                HotkeyEvent::Stop => stop_recording(&app_cb),
                HotkeyEvent::Cancel => cancel_recording(&app_cb),
                HotkeyEvent::PasteLast => paste_last_dictation(&app_cb),
            },
        )
        .map_err(|e| e.to_string())?;

    *slot = Some(handle);
    Ok(())
}

pub fn is_recording(app: &AppHandle) -> bool {
    let state = app.state::<AppState>();
    state
        .active
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .is_some()
}

pub fn toggle_dictation(app: &AppHandle) {
    if is_recording(app) {
        stop_recording(app);
    } else {
        start_recording(app);
    }
}

pub fn start_recording(app: &AppHandle) {
    let state = app.state::<AppState>();
    {
        let active_guard = state.active.lock().unwrap_or_else(|e| e.into_inner());
        if active_guard.is_some() {
            return;
        }
    }

    let cfg = state
        .config
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .clone();
    let mut injector = TextInjector::default();
    injector.begin_session();
    let injector = Arc::new(Mutex::new(injector));
    let cancelled = Arc::new(AtomicBool::new(false));

    if let Some(ref hk) = *state
        .hotkey_handle
        .lock()
        .unwrap_or_else(|e| e.into_inner())
    {
        hk.set_cancel_armed(true);
    }

    if cfg.sounds_enabled {
        play_sound_with_preset_async(
            SoundKind::Start,
            SoundPreset::parse(&cfg.sound_preset),
            cfg.sound_volume,
        );
    }

    show_overlay_window(app);
    emit_overlay(app, "recording", "", 0.05, "");

    let (audio_tx, audio_rx) = mpsc::channel::<Vec<f32>>();
    let tx_audio = audio_tx.clone();
    let app_audio = app.clone();
    let app_err = app.clone();
    let mic_idx = cfg.microphone_index.and_then(|v| usize::try_from(v).ok());
    let sens = f32::from(cfg.overlay_sensitivity.clamp(50, 400)) / 100.0;

    let recorder = match AudioRecorder::start(
        mic_idx,
        Arc::new(move |chunk, level| {
            let _ = tx_audio.send(chunk);
            let scaled_level = (level * sens).clamp(0.0, 1.0);
            let _ = app_audio.emit("overlay:level", scaled_level);
        }),
        Arc::new(move |err| {
            show_overlay_window_sized(&app_err, true);
            emit_overlay(&app_err, "fallback", "", 0.0, &format!("Микрофон: {err}"));
        }),
    ) {
        Ok(r) => r,
        Err(err) => {
            if let Some(ref hk) = *state
                .hotkey_handle
                .lock()
                .unwrap_or_else(|e| e.into_inner())
            {
                hk.set_cancel_armed(false);
            }
            show_overlay_window_sized(app, true);
            emit_overlay(app, "fallback", "", 0.0, &err.to_string());
            return;
        }
    };

    let app_worker = app.clone();
    let cfg_worker = cfg.clone();
    let cancelled_worker = Arc::clone(&cancelled);
    let injector_worker = Arc::clone(&injector);

    let worker = thread::Builder::new()
        .name("voicehub-stt-worker".to_string())
        .spawn(move || {
            run_stt_worker(
                &app_worker,
                &cfg_worker,
                audio_rx,
                &cancelled_worker,
                &injector_worker,
            );
        })
        .ok();

    let mut active_guard = state.active.lock().unwrap_or_else(|e| e.into_inner());
    *active_guard = Some(ActiveRecording {
        recorder,
        started_at: Instant::now(),
        cancelled,
        audio_tx: Some(audio_tx),
        worker,
    });
}

pub fn stop_recording(app: &AppHandle) {
    let state = app.state::<AppState>();
    let rec = {
        let mut active_guard = state.active.lock().unwrap_or_else(|e| e.into_inner());
        active_guard.take()
    };
    let Some(mut rec) = rec else {
        return;
    };

    if let Some(ref hk) = *state
        .hotkey_handle
        .lock()
        .unwrap_or_else(|e| e.into_inner())
    {
        hk.set_cancel_armed(false);
    }

    let elapsed_ms = rec.started_at.elapsed().as_millis() as u64;
    let cfg = state
        .config
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .clone();
    if cfg.sounds_enabled && should_play_stop_sound(elapsed_ms) {
        play_sound_with_preset_async(
            SoundKind::Stop,
            SoundPreset::parse(&cfg.sound_preset),
            cfg.sound_volume,
        );
    }

    rec.recorder.stop();
    drop(rec.audio_tx.take());
    emit_overlay(app, "finalizing", "", 0.0, "");

    // Join STT worker off the hotkey listener thread so hotkeys stay responsive.
    if let Some(handle) = rec.worker.take() {
        thread::spawn(move || {
            let _ = handle.join();
        });
    }
}

pub fn cancel_recording(app: &AppHandle) {
    let state = app.state::<AppState>();
    let rec = {
        let mut active_guard = state.active.lock().unwrap_or_else(|e| e.into_inner());
        active_guard.take()
    };
    let Some(mut rec) = rec else {
        return;
    };

    if let Some(ref hk) = *state
        .hotkey_handle
        .lock()
        .unwrap_or_else(|e| e.into_inner())
    {
        hk.set_cancel_armed(false);
    }

    rec.cancelled.store(true, Ordering::Relaxed);
    let cfg = state
        .config
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .clone();
    if cfg.sounds_enabled {
        play_sound_with_preset_async(
            SoundKind::Cancel,
            SoundPreset::parse(&cfg.sound_preset),
            cfg.sound_volume,
        );
    }

    rec.recorder.stop();
    drop(rec.audio_tx.take());
    hide_overlay_window(app);

    if let Some(handle) = rec.worker.take() {
        thread::spawn(move || {
            let _ = handle.join();
        });
    }
}

pub fn paste_last_dictation(app: &AppHandle) {
    let state = app.state::<AppState>();
    let latest = {
        let hist = state.history.lock().unwrap_or_else(|e| e.into_inner());
        hist.latest().ok().flatten()
    };
    let Some(entry) = latest else {
        return;
    };
    let mut injector = TextInjector::default();
    injector.begin_session();
    if let Err(err) = injector.type_text(&entry.text) {
        show_overlay_window_sized(app, true);
        emit_overlay(app, "fallback", &entry.text, 0.0, &err.to_string());
    }
}

fn run_stt_worker(
    app: &AppHandle,
    cfg: &AppConfig,
    audio_rx: mpsc::Receiver<Vec<f32>>,
    cancelled: &AtomicBool,
    injector: &Arc<Mutex<TextInjector>>,
) {
    let post = PostprocessOptions::from_config(cfg);
    let result: Result<(String, String, bool, Option<String>), String> = if cfg.processing_mode
        == "server"
    {
        transcribe_via_server(cfg, audio_rx, cancelled)
            .map(|t| (t, format!("server:{}", cfg.provider), false, None))
    } else {
        match cfg.provider.as_str() {
            "gigaam" | "gigaam-10k" | "custom" => {
                transcribe_with_gigaam(app, cfg, audio_rx, cancelled, &post)
                    .map(|t| (t, cfg.provider.clone(), false, None))
            }
            _ => transcribe_with_tinyasr(app, cfg, audio_rx, cancelled, &post, injector).map(
                |(t, already_typed, live_err)| (t, "tinyasr".to_string(), already_typed, live_err),
            ),
        }
    };

    if cancelled.load(Ordering::Relaxed) {
        return;
    }

    match result {
        Ok((text, used_provider, already_typed, live_inject_err)) => {
            let trimmed = text.trim().to_string();
            if trimmed.is_empty() {
                hide_overlay_window(app);
                return;
            }
            {
                let state = app.state::<AppState>();
                let hist = state.history.lock().unwrap_or_else(|e| e.into_inner());
                let _ = hist.add(&trimmed, &used_provider, "local");
            }
            let _ = app.emit("history:updated", ());

            if already_typed {
                if let Some(err) = live_inject_err {
                    show_overlay_window_sized(app, true);
                    emit_overlay(app, "fallback", &trimmed, 0.0, &err);
                } else {
                    hide_overlay_window(app);
                }
                return;
            }

            let inject_res = {
                let inj = injector.lock().unwrap_or_else(|e| e.into_inner());
                inj.type_text(&trimmed)
            };

            match inject_res {
                Ok(()) => hide_overlay_window(app),
                Err(err) => {
                    show_overlay_window_sized(app, true);
                    emit_overlay(app, "fallback", &trimmed, 0.0, &err.to_string());
                }
            }
        }
        Err(err) => {
            show_overlay_window_sized(app, true);
            emit_overlay(app, "fallback", "", 0.0, &err);
        }
    }
}

fn transcribe_with_tinyasr(
    app: &AppHandle,
    cfg: &AppConfig,
    audio_rx: mpsc::Receiver<Vec<f32>>,
    cancelled: &AtomicBool,
    post: &PostprocessOptions,
    injector: &Arc<Mutex<TextInjector>>,
) -> Result<(String, bool, Option<String>), String> {
    let engine = get_or_load_tinyasr(app)?;
    let lang = normalize_lang(&cfg.language);
    let mut session = engine.start_session(&[lang], post.clone());
    let mut committed = Vec::<String>::new();
    let mut typed_chars: usize = 0;
    let mut inject_error: Option<String> = None;

    let mut flush_commit = |c: String| {
        if c.is_empty() {
            return;
        }
        committed.push(c.clone());
        if inject_error.is_none() {
            let to_type = if typed_chars > 0 { format!(" {c}") } else { c };
            let res = {
                let inj = injector.lock().unwrap_or_else(|e| e.into_inner());
                inj.type_chunk(&to_type)
            };
            match res {
                Ok(()) => typed_chars += to_type.chars().count(),
                Err(err) => inject_error = Some(err.to_string()),
            }
        }
    };

    while let Ok(chunk) = audio_rx.recv() {
        if cancelled.load(Ordering::Relaxed) {
            return Ok((String::new(), false, None));
        }
        for ev in session.push_f32(&chunk) {
            if let SttEvent::Commit(c) = ev {
                flush_commit(c);
            }
        }
    }

    if cancelled.load(Ordering::Relaxed) {
        return Ok((String::new(), false, None));
    }

    let mut done_text = None;
    for ev in session.finish() {
        match ev {
            SttEvent::Commit(c) => flush_commit(c),
            SttEvent::Done(text) => done_text = Some(text),
            SttEvent::Partial(_) | SttEvent::Error(_) => {}
        }
    }
    let final_text = done_text.unwrap_or_else(|| committed.join(" "));
    Ok((final_text, typed_chars > 0, inject_error))
}

fn transcribe_with_gigaam(
    app: &AppHandle,
    cfg: &AppConfig,
    audio_rx: mpsc::Receiver<Vec<f32>>,
    cancelled: &AtomicBool,
    post: &PostprocessOptions,
) -> Result<String, String> {
    let mut pcm = Vec::<f32>::new();
    while let Ok(chunk) = audio_rx.recv() {
        if cancelled.load(Ordering::Relaxed) {
            return Ok(String::new());
        }
        pcm.extend_from_slice(&chunk);
    }
    if cancelled.load(Ordering::Relaxed) || pcm.is_empty() {
        return Ok(String::new());
    }
    // Discard ultra-short taps (< 250 ms) silently
    if pcm.len() < 4_000 {
        return Ok(String::new());
    }

    let model_path = resolve_gigaam_path(app, cfg)?;
    let engine = get_or_load_gigaam(app, &model_path)?;
    engine
        .transcribe_f32(&pcm, Some(normalize_lang(&cfg.language)), post)
        .map_err(|e| e.to_string())
}

fn transcribe_via_server(
    cfg: &AppConfig,
    audio_rx: mpsc::Receiver<Vec<f32>>,
    cancelled: &AtomicBool,
) -> Result<String, String> {
    let mut pcm = Vec::<f32>::new();
    while let Ok(chunk) = audio_rx.recv() {
        if cancelled.load(Ordering::Relaxed) {
            return Ok(String::new());
        }
        pcm.extend_from_slice(&chunk);
    }
    if cancelled.load(Ordering::Relaxed) || pcm.len() < 4_000 {
        return Ok(String::new());
    }

    let wav = encode_wav_pcm16(&pcm, 16_000);
    let client =
        RemoteServerClient::new(&cfg.server_url, &cfg.api_token).map_err(|e| e.to_string())?;
    let server_provider = if cfg.provider == "tinyasr" {
        "tinyasr"
    } else {
        "gigaam"
    };
    let resp = client
        .transcribe_audio(
            wav,
            "dictation.wav",
            server_provider,
            "raw",
            normalize_lang(&cfg.language),
            &cfg.prompt,
            &cfg.dictionary,
            &cfg.snippets,
        )
        .map_err(|e| e.to_string())?;
    Ok(resp.text)
}

fn get_or_load_tinyasr(app: &AppHandle) -> Result<TinyAsrEngine, String> {
    let state = app.state::<AppState>();
    {
        let guard = state
            .tinyasr_cache
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        if let Some(ref eng) = *guard {
            return Ok(eng.clone());
        }
    }

    let models_dir = default_models_dir();
    let asr_path = models_dir.join(TINYASR_MODEL_FILENAME);
    let vad_path = models_dir.join(TINYASR_VAD_FILENAME);
    if !is_nonempty_file(&asr_path) || !is_nonempty_file(&vad_path) {
        emit_overlay(app, "finalizing", "Скачиваю tinyasr (~32 МБ)…", 0.0, "");
        ensure_tinyasr_models(&models_dir, None).map_err(|e| e.to_string())?;
    }

    let threads = thread::available_parallelism()
        .map(|n| (n.get() / 2).clamp(1, 4))
        .unwrap_or(4);
    let engine = TinyAsrEngine::load(&asr_path, &vad_path, threads).map_err(|e| e.to_string())?;
    let mut guard = state
        .tinyasr_cache
        .lock()
        .unwrap_or_else(|e| e.into_inner());
    *guard = Some(engine.clone());
    Ok(engine)
}

fn resolve_gigaam_path(app: &AppHandle, cfg: &AppConfig) -> Result<PathBuf, String> {
    let models_dir = default_models_dir();
    match cfg.provider.as_str() {
        "custom" => {
            let p = PathBuf::from(cfg.local_model_path.trim());
            if !is_nonempty_file(&p) {
                return Err(format!("Свой GGUF-файл не найден: {}", p.display()));
            }
            Ok(p)
        }
        "gigaam-10k" => {
            let p = models_dir.join(GIGAAM_DEV_10K_FILENAME);
            if !is_nonempty_file(&p) {
                emit_overlay(
                    app,
                    "finalizing",
                    "Скачиваю GigaAM-Dev 10K (243 МБ)…",
                    0.0,
                    "",
                );
                ensure_gigaam_model(&models_dir, true, None).map_err(|e| e.to_string())?;
            }
            Ok(p)
        }
        _ => {
            let p = models_dir.join(GIGAAM_DEV_FILENAME);
            if !is_nonempty_file(&p) {
                emit_overlay(app, "finalizing", "Скачиваю GigaAM-Dev (243 МБ)…", 0.0, "");
                ensure_gigaam_model(&models_dir, false, None).map_err(|e| e.to_string())?;
            }
            Ok(p)
        }
    }
}

fn get_or_load_gigaam(app: &AppHandle, path: &Path) -> Result<GigaAmEngine, String> {
    let state = app.state::<AppState>();
    {
        let guard = state.gigaam_cache.lock().unwrap_or_else(|e| e.into_inner());
        if let Some((ref cached_path, ref eng)) = *guard
            && cached_path == path
        {
            return Ok(eng.clone());
        }
    }

    let threads = thread::available_parallelism()
        .map(|n| (n.get() as i32 / 2).clamp(1, 4))
        .unwrap_or(4);
    let engine = GigaAmEngine::load(path, threads).map_err(|e| e.to_string())?;
    let mut guard = state.gigaam_cache.lock().unwrap_or_else(|e| e.into_inner());
    *guard = Some((path.to_path_buf(), engine.clone()));
    Ok(engine)
}

fn normalize_lang(raw: &str) -> &str {
    match raw.trim() {
        "" | "multi" | "auto" => "ru",
        other => other,
    }
}

fn encode_wav_pcm16(samples: &[f32], sample_rate: u32) -> Vec<u8> {
    let data_bytes = (samples.len() * 2) as u32;
    let mut out = Vec::with_capacity(44 + data_bytes as usize);
    out.extend_from_slice(b"RIFF");
    out.extend_from_slice(&(36 + data_bytes).to_le_bytes());
    out.extend_from_slice(b"WAVE");
    out.extend_from_slice(b"fmt ");
    out.extend_from_slice(&16u32.to_le_bytes());
    out.extend_from_slice(&1u16.to_le_bytes()); // PCM
    out.extend_from_slice(&1u16.to_le_bytes()); // mono
    out.extend_from_slice(&sample_rate.to_le_bytes());
    out.extend_from_slice(&(sample_rate * 2).to_le_bytes());
    out.extend_from_slice(&2u16.to_le_bytes());
    out.extend_from_slice(&16u16.to_le_bytes());
    out.extend_from_slice(b"data");
    out.extend_from_slice(&data_bytes.to_le_bytes());
    for &s in samples {
        let clamped = (s.clamp(-1.0, 1.0) * 32767.0) as i16;
        out.extend_from_slice(&clamped.to_le_bytes());
    }
    out
}
