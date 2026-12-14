#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct MonitorRect {
    pub left: i32,
    pub top: i32,
    pub width: i32,
    pub height: i32,
}

#[cfg(target_os = "windows")]
pub fn active_monitor_work_area() -> Option<MonitorRect> {
    use std::mem::size_of;
    use windows_sys::Win32::Foundation::POINT;
    use windows_sys::Win32::Graphics::Gdi::{
        GetMonitorInfoW, MONITOR_DEFAULTTONEAREST, MONITORINFO, MonitorFromPoint, MonitorFromWindow,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{GetCursorPos, GetForegroundWindow};

    // SAFETY: Win32 read-only queries with zeroed/sized output structs.
    unsafe {
        let hwnd = GetForegroundWindow();
        let hmon = if !hwnd.is_null() {
            MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        } else {
            let mut pt = POINT { x: 0, y: 0 };
            if GetCursorPos(&mut pt) == 0 {
                return None;
            }
            MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST)
        };
        if hmon.is_null() {
            return None;
        }
        let mut info: MONITORINFO = std::mem::zeroed();
        info.cbSize = size_of::<MONITORINFO>() as u32;
        if GetMonitorInfoW(hmon, &mut info) == 0 {
            return None;
        }
        let r = info.rcWork;
        Some(MonitorRect {
            left: r.left,
            top: r.top,
            width: r.right - r.left,
            height: r.bottom - r.top,
        })
    }
}

#[cfg(not(target_os = "windows"))]
pub fn active_monitor_work_area() -> Option<MonitorRect> {
    None
}

#[cfg(target_os = "windows")]
pub fn show_overlay_no_activate(raw_hwnd: isize, x: i32, y: i32, width: i32, height: i32) {
    use windows_sys::Win32::Foundation::HWND;
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        GWL_EXSTYLE, GetWindowLongPtrW, HWND_TOPMOST, SWP_NOACTIVATE, SWP_SHOWWINDOW,
        SetWindowLongPtrW, SetWindowPos, WS_EX_NOACTIVATE, WS_EX_TOOLWINDOW, WS_EX_TOPMOST,
    };

    if raw_hwnd == 0 {
        return;
    }
    let hwnd = raw_hwnd as HWND;
    // SAFETY: valid native window handle supplied by Tauri `WebviewWindow::hwnd()`.
    unsafe {
        let ex_style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        let desired = ex_style | (WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST) as isize;
        if desired != ex_style {
            SetWindowLongPtrW(hwnd, GWL_EXSTYLE, desired);
        }
        SetWindowPos(
            hwnd,
            HWND_TOPMOST,
            x,
            y,
            width.max(1),
            height.max(1),
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        );
    }
}

#[cfg(not(target_os = "windows"))]
pub fn show_overlay_no_activate(_raw_hwnd: isize, _x: i32, _y: i32, _width: i32, _height: i32) {}

#[cfg(target_os = "windows")]
pub fn hide_overlay_native(raw_hwnd: isize) {
    use windows_sys::Win32::Foundation::HWND;
    use windows_sys::Win32::UI::WindowsAndMessaging::{SW_HIDE, ShowWindow};

    if raw_hwnd == 0 {
        return;
    }
    let hwnd = raw_hwnd as HWND;
    // SAFETY: valid native window handle supplied by Tauri `WebviewWindow::hwnd()`.
    unsafe {
        ShowWindow(hwnd, SW_HIDE);
    }
}

#[cfg(not(target_os = "windows"))]
pub fn hide_overlay_native(_raw_hwnd: isize) {}
