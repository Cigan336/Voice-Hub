use std::path::Path;

use crate::PlatformError;

#[cfg(target_os = "windows")]
pub fn is_autostart_enabled(app_name: &str) -> bool {
    use winreg::RegKey;
    use winreg::enums::HKEY_CURRENT_USER;

    let hkcu = RegKey::predef(HKEY_CURRENT_USER);
    let Ok(key) = hkcu.open_subkey(r"Software\Microsoft\Windows\CurrentVersion\Run") else {
        return false;
    };
    key.get_value::<String, _>(app_name).is_ok()
}

#[cfg(target_os = "windows")]
pub fn set_autostart(app_name: &str, exe_path: &Path, enabled: bool) -> Result<(), PlatformError> {
    use winreg::RegKey;
    use winreg::enums::HKEY_CURRENT_USER;

    let hkcu = RegKey::predef(HKEY_CURRENT_USER);
    let (key, _) = hkcu.create_subkey(r"Software\Microsoft\Windows\CurrentVersion\Run")?;
    if enabled {
        let cmd = format!("\"{}\"", exe_path.display());
        key.set_value(app_name, &cmd)?;
    } else {
        let _ = key.delete_value(app_name);
    }
    Ok(())
}

#[cfg(not(target_os = "windows"))]
fn desktop_entry_path(app_name: &str) -> std::path::PathBuf {
    let base = std::env::var_os("XDG_CONFIG_HOME")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| {
            let home = std::env::var_os("HOME").unwrap_or_default();
            std::path::PathBuf::from(home).join(".config")
        });
    base.join("autostart")
        .join(format!("{}.desktop", app_name.to_ascii_lowercase()))
}

#[cfg(not(target_os = "windows"))]
pub fn is_autostart_enabled(app_name: &str) -> bool {
    desktop_entry_path(app_name).exists()
}

#[cfg(not(target_os = "windows"))]
pub fn set_autostart(app_name: &str, exe_path: &Path, enabled: bool) -> Result<(), PlatformError> {
    let path = desktop_entry_path(app_name);
    if enabled {
        if let Some(parent) = path.parent() {
            std::fs::create_dir_all(parent)?;
        }
        let body = format!(
            "[Desktop Entry]\nType=Application\nName={app_name}\nExec=\"{}\"\nX-GNOME-Autostart-enabled=true\n",
            exe_path.display()
        );
        std::fs::write(path, body)?;
    } else if path.exists() {
        std::fs::remove_file(path)?;
    }
    Ok(())
}
