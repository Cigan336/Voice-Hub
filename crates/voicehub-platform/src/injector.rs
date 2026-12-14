use std::thread;
use std::time::{Duration, Instant};

use crate::PlatformError;

pub fn sanitize_chunk_preserve_leading(text: &str) -> String {
    let mut out = String::with_capacity(text.len());
    let mut prev_space = false;
    for ch in text.chars() {
        let c = if ch == '\r' || ch == '\n' { ' ' } else { ch };
        if c == ' ' {
            if !prev_space {
                out.push(' ');
            }
            prev_space = true;
        } else {
            out.push(c);
            prev_space = false;
        }
    }
    while out.ends_with(' ') {
        out.pop();
    }
    out
}

pub fn sanitize_text(text: &str) -> String {
    sanitize_chunk_preserve_leading(text)
        .trim_start()
        .to_string()
}

#[cfg(target_os = "windows")]
mod imp {
    use super::*;
    use std::mem::size_of;
    use windows_sys::Win32::UI::Input::KeyboardAndMouse::{
        GetAsyncKeyState, INPUT, INPUT_0, INPUT_KEYBOARD, KEYBDINPUT, KEYEVENTF_KEYUP,
        KEYEVENTF_UNICODE, SendInput, VK_BACK, VK_CONTROL, VK_LWIN, VK_MENU, VK_RWIN, VK_SHIFT,
        VK_V,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GUITHREADINFO, GetForegroundWindow, GetGUIThreadInfo, GetWindowThreadProcessId,
    };

    #[derive(Debug, Clone, Copy, Default)]
    pub struct FocusSnapshot {
        pub hwnd: u64,
        pub focus_hwnd: u64,
        pub has_caret: bool,
    }

    pub fn capture_focus_snapshot() -> FocusSnapshot {
        // SAFETY: Win32 read-only window/GUI thread queries with sized output struct.
        unsafe {
            let fg = GetForegroundWindow();
            if fg.is_null() {
                return FocusSnapshot::default();
            }
            let hwnd = fg as usize as u64;
            let tid = GetWindowThreadProcessId(fg, std::ptr::null_mut());
            let mut info: GUITHREADINFO = std::mem::zeroed();
            info.cbSize = size_of::<GUITHREADINFO>() as u32;
            if tid != 0 && GetGUIThreadInfo(tid, &mut info) != 0 {
                let focus_hwnd = info.hwndFocus as usize as u64;
                let has_caret = !info.hwndCaret.is_null()
                    || info.rcCaret.right > info.rcCaret.left
                    || info.rcCaret.bottom > info.rcCaret.top;
                FocusSnapshot {
                    hwnd,
                    focus_hwnd,
                    has_caret,
                }
            } else {
                FocusSnapshot {
                    hwnd,
                    focus_hwnd: 0,
                    has_caret: false,
                }
            }
        }
    }

    pub fn active_window_id() -> u64 {
        // SAFETY: Win32 read-only window handle query with no pointers passed.
        unsafe { GetForegroundWindow() as usize as u64 }
    }

    pub fn modifiers_held() -> bool {
        let vks = [
            VK_CONTROL as i32,
            VK_SHIFT as i32,
            VK_MENU as i32,
            VK_LWIN as i32,
            VK_RWIN as i32,
        ];
        vks.iter().any(|&vk| {
            // SAFETY: Win32 keyboard state query.
            (unsafe { GetAsyncKeyState(vk) } as u16 & 0x8000) != 0
        })
    }

    fn send_inputs(inputs: &[INPUT]) -> Result<(), PlatformError> {
        if inputs.is_empty() {
            return Ok(());
        }
        // SAFETY: `inputs` points to valid initialized INPUT structs for the duration of the call.
        let sent = unsafe {
            SendInput(
                inputs.len() as u32,
                inputs.as_ptr(),
                size_of::<INPUT>() as i32,
            )
        };
        if sent == 0 {
            return Err(PlatformError::Injection(
                "Целевое окно не приняло ввод".to_string(),
            ));
        }
        Ok(())
    }

    fn key_input(w_vk: u16, w_scan: u16, flags: u32) -> INPUT {
        INPUT {
            r#type: INPUT_KEYBOARD,
            Anonymous: INPUT_0 {
                ki: KEYBDINPUT {
                    wVk: w_vk,
                    wScan: w_scan,
                    dwFlags: flags,
                    time: 0,
                    dwExtraInfo: 0,
                },
            },
        }
    }

    pub fn send_unicode(text: &str) -> Result<(), PlatformError> {
        if text.is_empty() {
            return Ok(());
        }
        let mut inputs = Vec::new();
        for unit in text.encode_utf16() {
            inputs.push(key_input(0, unit, KEYEVENTF_UNICODE));
            inputs.push(key_input(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP));
        }
        for chunk in inputs.chunks(40) {
            send_inputs(chunk)?;
            thread::sleep(Duration::from_millis(1));
        }
        Ok(())
    }

    pub fn send_backspaces(count: usize) -> Result<(), PlatformError> {
        for _ in 0..count {
            let pair = [
                key_input(VK_BACK, 0, 0),
                key_input(VK_BACK, 0, KEYEVENTF_KEYUP),
            ];
            send_inputs(&pair)?;
            thread::sleep(Duration::from_millis(3));
        }
        Ok(())
    }

    pub fn paste_via_clipboard(text: &str) -> Result<(), PlatformError> {
        let mut cb =
            arboard::Clipboard::new().map_err(|e| PlatformError::Clipboard(e.to_string()))?;
        let prev = cb.get_text().ok();
        cb.set_text(text.to_string())
            .map_err(|e| PlatformError::Clipboard(e.to_string()))?;
        thread::sleep(Duration::from_millis(60));
        let ctrl_v = [
            key_input(VK_CONTROL, 0, 0),
            key_input(VK_V, 0, 0),
            key_input(VK_V, 0, KEYEVENTF_KEYUP),
            key_input(VK_CONTROL, 0, KEYEVENTF_KEYUP),
        ];
        let send_res = send_inputs(&ctrl_v);
        thread::sleep(Duration::from_millis(220));
        if let Some(old) = prev {
            let _ = cb.set_text(old);
        }
        send_res
    }
}

#[cfg(not(target_os = "windows"))]
mod imp {
    use super::*;
    use std::io::Write;
    use std::process::{Command, Stdio};

    #[derive(Debug, Clone, Copy, Default)]
    pub struct FocusSnapshot {
        pub hwnd: u64,
        pub focus_hwnd: u64,
        pub has_caret: bool,
    }

    pub fn capture_focus_snapshot() -> FocusSnapshot {
        FocusSnapshot::default()
    }

    pub fn active_window_id() -> u64 {
        0
    }

    pub fn modifiers_held() -> bool {
        false
    }

    pub fn send_unicode(text: &str) -> Result<(), PlatformError> {
        inject_linux(text)
    }

    pub fn send_backspaces(count: usize) -> Result<(), PlatformError> {
        if count == 0 {
            return Ok(());
        }
        let is_wayland = std::env::var_os("WAYLAND_DISPLAY").is_some();
        if is_wayland {
            let mut cmd = Command::new("wtype");
            for _ in 0..count {
                cmd.args(["-k", "BackSpace"]);
            }
            let _ = cmd.status();
        } else {
            let args = vec!["BackSpace"; count];
            let _ = Command::new("xdotool").arg("key").args(args).status();
        }
        Ok(())
    }

    pub fn paste_via_clipboard(text: &str) -> Result<(), PlatformError> {
        inject_linux(text)
    }

    fn inject_linux(text: &str) -> Result<(), PlatformError> {
        if text.is_empty() {
            return Ok(());
        }
        let is_wayland = std::env::var_os("WAYLAND_DISPLAY").is_some();
        if is_wayland {
            if let Ok(mut child) = Command::new("wtype").arg("-").stdin(Stdio::piped()).spawn() {
                if let Some(mut stdin) = child.stdin.take() {
                    let _ = stdin.write_all(text.as_bytes());
                }
                if child.wait().map(|s| s.success()).unwrap_or(false) {
                    return Ok(());
                }
            }
        } else if let Ok(status) = Command::new("xdotool")
            .args(["type", "--clearmodifiers", "--delay", "1", "--", text])
            .status()
            && status.success()
        {
            return Ok(());
        }

        // Fallback: copy to clipboard so the user can paste with Ctrl+V.
        let mut cb =
            arboard::Clipboard::new().map_err(|e| PlatformError::Clipboard(e.to_string()))?;
        cb.set_text(text.to_string())
            .map_err(|e| PlatformError::Clipboard(e.to_string()))?;
        Err(PlatformError::Injection(
            "Текст скопирован в буфер (установите wtype для Wayland или xdotool для X11)"
                .to_string(),
        ))
    }
}

pub fn active_window_id() -> u64 {
    imp::active_window_id()
}

pub fn modifiers_held() -> bool {
    imp::modifiers_held()
}

pub fn copy_to_clipboard(text: &str) -> Result<(), PlatformError> {
    let mut cb = arboard::Clipboard::new().map_err(|e| PlatformError::Clipboard(e.to_string()))?;
    cb.set_text(text.to_string())
        .map_err(|e| PlatformError::Clipboard(e.to_string()))
}

#[derive(Debug, Default)]
pub struct TextInjector {
    target_window_id: u64,
    target_focus_hwnd: u64,
    target_had_caret: bool,
}

impl TextInjector {
    pub fn begin_session(&mut self) {
        let snap = imp::capture_focus_snapshot();
        self.target_window_id = snap.hwnd;
        self.target_focus_hwnd = snap.focus_hwnd;
        self.target_had_caret = snap.has_caret;
    }

    fn check_focus(&self) -> Result<(), PlatformError> {
        #[cfg(target_os = "windows")]
        if self.target_window_id != 0 {
            let cur = imp::capture_focus_snapshot();
            if cur.hwnd != 0 && cur.hwnd != self.target_window_id {
                return Err(PlatformError::FocusChanged);
            }
            if self.target_focus_hwnd != 0 && cur.focus_hwnd != self.target_focus_hwnd {
                return Err(PlatformError::FocusChanged);
            }
            if self.target_had_caret && !cur.has_caret {
                return Err(PlatformError::FocusChanged);
            }
        }
        Ok(())
    }

    pub fn type_text(&self, raw_text: &str) -> Result<(), PlatformError> {
        let text = sanitize_text(raw_text);
        self.inject_sanitized(&text)
    }

    pub fn type_chunk(&self, raw_text: &str) -> Result<(), PlatformError> {
        let text = sanitize_chunk_preserve_leading(raw_text);
        self.inject_sanitized(&text)
    }

    fn inject_sanitized(&self, text: &str) -> Result<(), PlatformError> {
        if text.is_empty() {
            return Ok(());
        }

        self.check_focus()?;
        wait_for_modifiers_release(Duration::from_millis(350));

        if text.chars().count() <= 40 {
            imp::send_unicode(text)
        } else {
            imp::paste_via_clipboard(text)
        }
    }

    pub fn send_backspaces(&self, count: usize) -> Result<(), PlatformError> {
        if count == 0 {
            return Ok(());
        }
        self.check_focus()?;
        wait_for_modifiers_release(Duration::from_millis(350));
        imp::send_backspaces(count)
    }
}

fn wait_for_modifiers_release(timeout: Duration) {
    let deadline = Instant::now() + timeout;
    while modifiers_held() && Instant::now() < deadline {
        thread::sleep(Duration::from_millis(10));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sanitizes_newlines_and_spaces() {
        assert_eq!(
            sanitize_text("первая\r\nвторая\n\nтретья"),
            "первая вторая третья"
        );
        assert_eq!(sanitize_text("  много   пробелов \n "), "много пробелов");
        assert_eq!(sanitize_text(""), "");
    }

    #[test]
    fn preserves_single_leading_space_for_chunks() {
        assert_eq!(
            sanitize_chunk_preserve_leading("  следующее\nслово  "),
            " следующее слово"
        );
        assert_eq!(sanitize_chunk_preserve_leading("начало  "), "начало");
        assert_eq!(sanitize_chunk_preserve_leading("   \n "), "");
    }
}
