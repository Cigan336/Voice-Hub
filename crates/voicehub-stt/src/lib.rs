pub mod events;
pub mod gigaam_engine;
pub mod models;
pub mod remote;
pub mod tinyasr_engine;

use thiserror::Error;

#[derive(Debug, Error)]
pub enum SttError {
    #[error("I/O error: {0}")]
    Io(#[from] std::io::Error),
    #[error("HTTP error: {0}")]
    Http(#[from] reqwest::Error),
    #[error("JSON error: {0}")]
    Json(#[from] serde_json::Error),
    #[error("tinyasr error: {0}")]
    TinyAsr(String),
    #[error("transcribe-cpp error: {0}")]
    TranscribeCpp(#[from] transcribe_cpp::Error),
}
