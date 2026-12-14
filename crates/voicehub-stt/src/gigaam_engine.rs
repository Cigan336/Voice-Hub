use std::path::Path;

use transcribe_cpp::{Backend, Model, ModelOptions, RunOptions, SessionOptions};

use crate::SttError;
use crate::events::{PostprocessOptions, SttEvent};

#[derive(Clone)]
pub struct GigaAmEngine {
    model: Model,
    n_threads: i32,
}

impl GigaAmEngine {
    pub fn load(model_path: &Path, n_threads: i32) -> Result<Self, SttError> {
        let opts = ModelOptions {
            backend: Backend::Cpu,
            ..Default::default()
        };
        let model = Model::load_with(model_path, &opts)?;
        Ok(Self { model, n_threads })
    }

    pub fn transcribe_f32(
        &self,
        pcm: &[f32],
        language: Option<&str>,
        postprocess: &PostprocessOptions,
    ) -> Result<String, SttError> {
        if pcm.is_empty() {
            return Ok(String::new());
        }
        let sess_opts = SessionOptions {
            n_threads: self.n_threads,
            ..Default::default()
        };
        let mut session = self.model.session_with(&sess_opts)?;
        let lang = match language.map(str::trim) {
            Some("") | Some("multi") | Some("auto") | None => Some("ru".to_string()),
            Some(l) => Some(l.to_string()),
        };
        let run_opts = RunOptions {
            language: lang,
            ..Default::default()
        };
        let result = session.run(pcm, &run_opts)?;
        Ok(postprocess.apply(&result.text))
    }

    pub fn start_session(
        &self,
        language: Option<String>,
        postprocess: PostprocessOptions,
    ) -> GigaAmSession {
        GigaAmSession {
            engine: self.clone(),
            language,
            postprocess,
            buffer: Vec::new(),
        }
    }
}

pub struct GigaAmSession {
    engine: GigaAmEngine,
    language: Option<String>,
    postprocess: PostprocessOptions,
    buffer: Vec<f32>,
}

impl GigaAmSession {
    pub fn push_f32(&mut self, samples: &[f32]) {
        self.buffer.extend_from_slice(samples);
    }

    pub fn finish(self) -> Vec<SttEvent> {
        match self
            .engine
            .transcribe_f32(&self.buffer, self.language.as_deref(), &self.postprocess)
        {
            Ok(text) => {
                if text.is_empty() {
                    vec![SttEvent::Done(String::new())]
                } else {
                    vec![SttEvent::Commit(text.clone()), SttEvent::Done(text)]
                }
            }
            Err(err) => vec![SttEvent::Error(err.to_string())],
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::models::{GIGAAM_DEV_FILENAME, default_models_dir, is_nonempty_file};

    #[test]
    fn loads_local_gigaam_if_present_and_runs_silence() {
        let model_path = default_models_dir().join(GIGAAM_DEV_FILENAME);
        if !is_nonempty_file(&model_path) {
            // Skip silently on CI machines without downloaded weights.
            return;
        }
        let engine = GigaAmEngine::load(&model_path, 4).expect("GigaAM model loads on CPU");
        let silence = vec![0.0f32; 8_000]; // 0.5 sec @ 16 kHz
        let text = engine
            .transcribe_f32(&silence, Some("ru"), &PostprocessOptions::default())
            .expect("silence transcription succeeds");
        assert!(text.len() < 32);
    }
}
