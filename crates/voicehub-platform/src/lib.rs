pub mod audio;
pub mod autostart;
pub mod hotkeys;
pub mod injector;
pub mod sounds;
pub mod window;

use thiserror::Error;

#[derive(Debug, Error)]
pub enum PlatformError {
    #[error("Audio error: {0}")]
    Audio(String),
    #[error("Clipboard error: {0}")]
    Clipboard(String),
    #[error("Input injection error: {0}")]
    Injection(String),
    #[error("Target window changed while dictating")]
    FocusChanged,
    #[error("Hotkey error: {0}")]
    Hotkey(String),
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
}
