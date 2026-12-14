use std::collections::BTreeMap;
use std::time::Duration;

use reqwest::blocking::multipart::{Form, Part};
use serde::Deserialize;

use crate::SttError;

#[derive(Debug, Clone)]
pub struct RemoteServerClient {
    base_url: String,
    api_token: String,
    http: reqwest::blocking::Client,
}

#[derive(Debug, Clone, Deserialize)]
pub struct RemoteTranscribeResponse {
    pub text: String,
    #[serde(default)]
    pub raw_text: String,
    #[serde(default)]
    pub provider: String,
    #[serde(default)]
    pub profile: String,
    #[serde(default)]
    pub llm_fallback: bool,
}

impl RemoteServerClient {
    pub fn new(base_url: &str, api_token: &str) -> Result<Self, SttError> {
        let http = reqwest::blocking::Client::builder()
            .timeout(Duration::from_secs(30))
            .build()?;
        Ok(Self {
            base_url: base_url.trim_end_matches('/').to_string(),
            api_token: api_token.trim().to_string(),
            http,
        })
    }

    pub fn check_health(&self) -> Result<serde_json::Value, SttError> {
        let url = format!("{}/health", self.base_url);
        let val = self
            .http
            .get(&url)
            .send()?
            .error_for_status()?
            .json::<serde_json::Value>()?;
        Ok(val)
    }

    #[allow(clippy::too_many_arguments)]
    pub fn transcribe_audio(
        &self,
        audio_bytes: Vec<u8>,
        filename: &str,
        provider: &str,
        profile: &str,
        language: &str,
        prompt: &str,
        dictionary: &BTreeMap<String, String>,
        snippets: &BTreeMap<String, String>,
    ) -> Result<RemoteTranscribeResponse, SttError> {
        let url = format!("{}/v1/transcribe", self.base_url);
        let file_part = Part::bytes(audio_bytes)
            .file_name(filename.to_string())
            .mime_str("audio/wav")?;

        let form = Form::new()
            .part("file", file_part)
            .text("provider", provider.to_string())
            .text("profile", profile.to_string())
            .text("language", language.to_string())
            .text("prompt", prompt.to_string())
            .text("dictionary", serde_json::to_string(dictionary)?)
            .text("snippets", serde_json::to_string(snippets)?);

        let mut req = self.http.post(&url).multipart(form);
        if !self.api_token.is_empty() {
            req = req.bearer_auth(&self.api_token);
        }

        let resp = req
            .send()?
            .error_for_status()?
            .json::<RemoteTranscribeResponse>()?;
        Ok(resp)
    }
}
