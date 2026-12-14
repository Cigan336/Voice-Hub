use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use serde::{Deserialize, Serialize};
use voicehub_core::config::parse_hotkey;

use crate::PlatformError;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum ShortcutMode {
    Toggle,
    Hold,
}

impl ShortcutMode {
    pub fn parse(raw: &str) -> Self {
        match raw.trim().to_ascii_lowercase().as_str() {
            "hold" => Self::Hold,
            _ => Self::Toggle,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum HotkeyEvent {
    Start,
    Stop,
    Toggle,
    Cancel,
    PasteLast,
}

/// Normalize modifier/key tokens captured by an interactive UI hotkey recorder.
pub fn format_hotkey_combo(
    ctrl: bool,
    shift: bool,
    alt: bool,
    meta: bool,
    key: &str,
) -> Result<String, PlatformError> {
    let mapped = if key == " " {
        "space".to_string()
    } else {
        match key.trim().to_ascii_lowercase().as_str() {
            "" => {
                return Err(PlatformError::Hotkey(
                    "Нажмите основную клавишу сочетания".to_string(),
                ));
            }
            "spacebar" | "space" => "space".to_string(),
            "escape" | "esc" => "esc".to_string(),
            "backquote" | "`" => "`".to_string(),
            other => other.to_string(),
        }
    };

    let mut parts = Vec::new();
    if ctrl {
        parts.push("ctrl".to_string());
    }
    if shift {
        parts.push("shift".to_string());
    }
    if alt {
        parts.push("alt".to_string());
    }
    if meta {
        parts.push("win".to_string());
    }
    parts.push(mapped);

    let candidate = parts.join("+");
    parse_hotkey(&candidate).map_err(PlatformError::Hotkey)?;
    Ok(candidate)
}

pub struct HotkeyHandle {
    stop_flag: Arc<AtomicBool>,
    cancel_armed: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl HotkeyHandle {
    pub fn set_cancel_armed(&self, armed: bool) {
        self.cancel_armed.store(armed, Ordering::Relaxed);
    }

    pub fn stop(&mut self) {
        self.stop_flag.store(true, Ordering::Relaxed);
        if let Some(h) = self.handle.take() {
            let _ = h.join();
        }
    }
}

impl Drop for HotkeyHandle {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(target_os = "windows")]
pub fn start_hotkey_listener<F>(
    main_hotkey: &str,
    paste_last_hotkey: &str,
    mode: ShortcutMode,
    on_event: F,
) -> Result<HotkeyHandle, PlatformError>
where
    F: Fn(HotkeyEvent) + Send + Sync + 'static,
{
    use std::ptr::null_mut;
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
        GetAsyncKeyState, RegisterHotKey, UnregisterHotKey,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{MSG, PM_REMOVE, PeekMessageW, WM_HOTKEY};

    const ID_MAIN: i32 = 1;
    const ID_CANCEL: i32 = 2;
    const ID_PASTE_LAST: i32 = 3;

    let (main_mods, main_vk) = parse_hotkey(main_hotkey).map_err(PlatformError::Hotkey)?;
    let paste_parsed = if paste_last_hotkey.trim().is_empty() {
        None
    } else {
        Some(parse_hotkey(paste_last_hotkey).map_err(PlatformError::Hotkey)?)
    };

    let stop_flag = Arc::new(AtomicBool::new(false));
    let cancel_armed = Arc::new(AtomicBool::new(false));
    let stop_worker = Arc::clone(&stop_flag);
    let cancel_worker = Arc::clone(&cancel_armed);
    let (ready_tx, ready_rx) = std::sync::mpsc::channel::<Result<(), PlatformError>>();

    let handle = thread::Builder::new()
        .name("voicehub-hotkeys".to_string())
        .spawn(move || {
            // SAFETY: called on the dedicated Win32 message-pump thread.
            let ok_main = unsafe { RegisterHotKey(null_mut(), ID_MAIN, main_mods, main_vk) } != 0;
            if !ok_main {
                let _ = ready_tx.send(Err(PlatformError::Hotkey(
                    "Не удалось зарегистрировать основную горячую клавишу".to_string(),
                )));
                return;
            }

            let mut paste_registered = false;
            if let Some((p_mods, p_vk)) = paste_parsed {
                // Non-fatal if paste-last shortcut collides with another app.
                paste_registered =
                    unsafe { RegisterHotKey(null_mut(), ID_PASTE_LAST, p_mods, p_vk) } != 0;
            }

            let _ = ready_tx.send(Ok(()));

            let mut cancel_registered = false;
            let mut holding = false;

            while !stop_worker.load(Ordering::Relaxed) {
                let want_cancel = cancel_worker.load(Ordering::Relaxed);
                if want_cancel != cancel_registered {
                    if want_cancel {
                        cancel_registered =
                            unsafe { RegisterHotKey(null_mut(), ID_CANCEL, 0x4000, 0x1B) } != 0;
                    } else {
                        unsafe { UnregisterHotKey(null_mut(), ID_CANCEL) };
                        cancel_registered = false;
                    }
                }

                let mut msg: MSG = unsafe { std::mem::zeroed() };
                while unsafe { PeekMessageW(&mut msg, null_mut(), 0, 0, PM_REMOVE) } != 0 {
                    if msg.message == WM_HOTKEY {
                        match msg.wParam as i32 {
                            ID_MAIN => {
                                if mode == ShortcutMode::Hold {
                                    if !holding {
                                        holding = true;
                                        on_event(HotkeyEvent::Start);
                                    }
                                } else {
                                    on_event(HotkeyEvent::Toggle);
                                }
                            }
                            ID_CANCEL => on_event(HotkeyEvent::Cancel),
                            ID_PASTE_LAST => on_event(HotkeyEvent::PasteLast),
                            _ => {}
                        }
                    }
                }

                if mode == ShortcutMode::Hold && holding {
                    let down = (unsafe { GetAsyncKeyState(main_vk as i32) } as u16 & 0x8000) != 0;
                    if !down {
                        holding = false;
                        on_event(HotkeyEvent::Stop);
                    }
                }

                thread::sleep(Duration::from_millis(12));
            }

            if cancel_registered {
                unsafe { UnregisterHotKey(null_mut(), ID_CANCEL) };
            }
            if paste_registered {
                unsafe { UnregisterHotKey(null_mut(), ID_PASTE_LAST) };
            }
            unsafe { UnregisterHotKey(null_mut(), ID_MAIN) };
        })
        .map_err(|e| PlatformError::Hotkey(e.to_string()))?;

    match ready_rx.recv() {
        Ok(Ok(())) => Ok(HotkeyHandle {
            stop_flag,
            cancel_armed,
            handle: Some(handle),
        }),
        Ok(Err(e)) => {
            let _ = handle.join();
            Err(e)
        }
        Err(_) => {
            let _ = handle.join();
            Err(PlatformError::Hotkey(
                "Поток горячих клавиш завершился неожиданно".to_string(),
            ))
        }
    }
}

#[cfg(not(target_os = "windows"))]
pub fn start_hotkey_listener<F>(
    main_hotkey: &str,
    paste_last_hotkey: &str,
    _mode: ShortcutMode,
    _on_event: F,
) -> Result<HotkeyHandle, PlatformError>
where
    F: Fn(HotkeyEvent) + Send + Sync + 'static,
{
    parse_hotkey(main_hotkey).map_err(PlatformError::Hotkey)?;
    if !paste_last_hotkey.trim().is_empty() {
        parse_hotkey(paste_last_hotkey).map_err(PlatformError::Hotkey)?;
    }
    Ok(HotkeyHandle {
        stop_flag: Arc::new(AtomicBool::new(false)),
        cancel_armed: Arc::new(AtomicBool::new(false)),
        handle: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn formats_interactive_hotkey_combos() {
        assert_eq!(
            format_hotkey_combo(true, true, false, false, " ").unwrap(),
            "ctrl+shift+space"
        );
        assert_eq!(
            format_hotkey_combo(true, false, true, false, "V").unwrap(),
            "ctrl+alt+v"
        );
        assert!(format_hotkey_combo(true, false, false, false, "").is_err());
        assert_eq!(ShortcutMode::parse("hold"), ShortcutMode::Hold);
        assert_eq!(ShortcutMode::parse("toggle"), ShortcutMode::Toggle);
    }
}
