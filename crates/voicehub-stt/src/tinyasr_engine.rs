use std::fs;
use std::path::Path;
use std::sync::Arc;

use tinyasr::{Event, Files, Models, Options, Session};

use crate::SttError;
use crate::events::{PostprocessOptions, SttEvent, join_tinyasr_words};

#[derive(Clone)]
pub struct TinyAsrEngine {
    models: Arc<Models>,
}

impl TinyAsrEngine {
    pub fn load(asr_path: &Path, vad_path: &Path, threads: usize) -> Result<Self, SttError> {
        let asr_bytes = fs::read(asr_path)?;
        let vad_bytes = fs::read(vad_path)?;
        let mut models = Models::load(Files {
            asr: &asr_bytes,
            vad: &vad_bytes,
        })
        .map_err(|e| SttError::TinyAsr(format!("{e:?}")))?;
        if threads > 1 {
            models.set_threads(threads);
        }
        Ok(Self {
            models: Arc::new(models),
        })
    }

    pub fn langs(&self) -> Vec<&str> {
        self.models.langs()
    }

    pub fn start_session<'m>(
        &'m self,
        langs: &[&str],
        postprocess: PostprocessOptions,
    ) -> TinyAsrSession<'m> {
        let session = Session::new(&self.models, langs, Options::default());
        TinyAsrSession {
            session,
            postprocess,
            committed_parts: Vec::new(),
        }
    }
}

pub struct TinyAsrSession<'m> {
    session: Session<'m>,
    postprocess: PostprocessOptions,
    committed_parts: Vec<String>,
}

impl<'m> TinyAsrSession<'m> {
    pub fn push_f32(&mut self, samples: &[f32]) -> Vec<SttEvent> {
        let raw_events = self.session.push(samples);
        self.translate_events(raw_events)
    }

    pub fn finish(&mut self) -> Vec<SttEvent> {
        let raw_events = self.session.finish();
        let mut events = self.translate_events(raw_events);
        let joined = self.committed_parts.join(" ");
        let final_text = self.postprocess.apply(&joined);
        events.push(SttEvent::Done(final_text));
        events
    }

    fn translate_events(&mut self, raw_events: Vec<Event>) -> Vec<SttEvent> {
        let mut out = Vec::new();
        for ev in raw_events {
            match ev {
                Event::Partial { open, tail } => {
                    let mut combined = open;
                    combined.extend(tail);
                    let raw = join_tinyasr_words(&combined);
                    let cleaned = self.postprocess.apply(&raw);
                    if !cleaned.is_empty() {
                        out.push(SttEvent::Partial(cleaned));
                    }
                }
                Event::Commit(words) => {
                    let raw = join_tinyasr_words(&words);
                    let cleaned = self.postprocess.apply(&raw);
                    if !cleaned.is_empty() {
                        self.committed_parts.push(cleaned.clone());
                        out.push(SttEvent::Commit(cleaned));
                    }
                }
                Event::Replace(words) => {
                    let raw = join_tinyasr_words(&words);
                    let cleaned = self.postprocess.apply(&raw);
                    self.committed_parts.clear();
                    if !cleaned.is_empty() {
                        self.committed_parts.push(cleaned.clone());
                        out.push(SttEvent::Commit(cleaned));
                    }
                }
                Event::Language(_) | Event::Eou { .. } => {}
            }
        }
        out
    }
}
