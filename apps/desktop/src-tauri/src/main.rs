#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod commands;
mod state;

use tauri::menu::{Menu, MenuItem};
use tauri::tray::{MouseButton, MouseButtonState, TrayIconBuilder, TrayIconEvent};
use tauri::{Manager, WindowEvent};

use crate::state::{AppState, register_hotkeys_from_config, toggle_dictation};

fn show_main_window(app: &tauri::AppHandle) {
    if let Some(win) = app.get_webview_window("main") {
        let _ = win.show();
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

fn main() {
    let app_state = AppState::initialize().expect("Не удалось инициализировать Voice Hub");

    tauri::Builder::default()
        .manage(app_state)
        .setup(|app| {
            let handle = app.handle().clone();
            let cfg = {
                let st = app.state::<AppState>();
                let g = st.config.lock().unwrap_or_else(|e| e.into_inner());
                g.clone()
            };

            if let Err(err) = register_hotkeys_from_config(&handle, &cfg) {
                eprintln!("Предупреждение при регистрации хоткеев: {err}");
            }

            let toggle_item = MenuItem::with_id(
                app,
                "toggle",
                "Начать / остановить запись",
                true,
                None::<&str>,
            )?;
            let settings_item =
                MenuItem::with_id(app, "settings", "Настройки и история", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "Выход", true, None::<&str>)?;
            let menu = Menu::with_items(app, &[&toggle_item, &settings_item, &quit_item])?;

            let mut tray_builder = TrayIconBuilder::new()
                .menu(&menu)
                .tooltip("Voice Hub — Голосовая диктовка")
                .on_menu_event(|app, event| match event.id.as_ref() {
                    "toggle" => toggle_dictation(app),
                    "settings" => show_main_window(app),
                    "quit" => app.exit(0),
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        show_main_window(tray.app_handle());
                    }
                });

            if let Some(icon) = app.default_window_icon().cloned() {
                tray_builder = tray_builder.icon(icon);
            }
            tray_builder.build(app)?;

            Ok(())
        })
        .on_window_event(|window, event| {
            if window.label() == "main"
                && let WindowEvent::CloseRequested { api, .. } = event
            {
                api.prevent_close();
                let _ = window.hide();
            }
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_config,
            commands::save_config,
            commands::format_hotkey,
            commands::list_microphones,
            commands::preview_sound,
            commands::list_available_models,
            commands::download_model,
            commands::check_remote_server,
            commands::list_history,
            commands::delete_history_item,
            commands::clear_history,
            commands::copy_text,
            commands::trigger_toggle,
            commands::hide_overlay,
        ])
        .run(tauri::generate_context!())
        .expect("Ошибка запуска Voice Hub");
}
