use voicehub_core::config::AppConfig;
use voicehub_core::phonetic::parse_glossary;
use voicehub_core::postprocess::apply_deterministic_cleanup;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum SttEvent {
    Partial(String),
    Commit(String),
    Done(String),
    Error(String),
}

#[derive(Debug, Clone, Default)]
pub struct PostprocessOptions {
    pub dictionary: Vec<(String, String)>,
    pub snippets: Vec<(String, String)>,
    pub glossary: Vec<String>,
}

impl PostprocessOptions {
    pub fn from_config(cfg: &AppConfig) -> Self {
        let dictionary: Vec<(String, String)> = cfg
            .dictionary
            .iter()
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();
        let snippets: Vec<(String, String)> = cfg
            .snippets
            .iter()
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();
        let prompt_opt = if cfg.prompt.trim().is_empty() {
            None
        } else {
            Some(cfg.prompt.as_str())
        };
        let glossary = parse_glossary(prompt_opt, Some(&dictionary));
        Self {
            dictionary,
            snippets,
            glossary,
        }
    }

    pub fn apply(&self, text: &str) -> String {
        if text.trim().is_empty() {
            return String::new();
        }
        let dict = if self.dictionary.is_empty() {
            None
        } else {
            Some(self.dictionary.as_slice())
        };
        let snips = if self.snippets.is_empty() {
            None
        } else {
            Some(self.snippets.as_slice())
        };
        let gl = if self.glossary.is_empty() {
            None
        } else {
            Some(self.glossary.as_slice())
        };
        apply_deterministic_cleanup(text, dict, snips, gl)
    }
}

/// Convert PCM16 mono samples to normalized f32 samples in [-1.0, 1.0].
pub fn pcm16_to_f32(samples: &[i16]) -> Vec<f32> {
    samples.iter().map(|&s| f32::from(s) / 32768.0).collect()
}

/// Convert raw little-endian PCM16 bytes to normalized f32 samples in [-1.0, 1.0].
pub fn pcm16_bytes_to_f32(bytes: &[u8]) -> Vec<f32> {
    let usable = bytes.len() - (bytes.len() % 2);
    bytes[..usable]
        .as_chunks::<2>()
        .0
        .iter()
        .map(|&pair| {
            let sample = i16::from_le_bytes(pair);
            f32::from(sample) / 32768.0
        })
        .collect()
}

/// Join tinyasr `Word` items respecting `Word.join`.
pub fn join_tinyasr_words(words: &[tinyasr::Word]) -> String {
    let mut out = String::new();
    for w in words {
        let piece = w.text.trim();
        if piece.is_empty() {
            continue;
        }
        if out.is_empty() || w.join {
            out.push_str(piece);
        } else {
            out.push(' ');
            out.push_str(piece);
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn converts_pcm16_and_joins_words() {
        let raw = [0i16, 16384, -32768];
        let f32s = pcm16_to_f32(&raw);
        assert!((f32s[0] - 0.0).abs() < 1e-6);
        assert!((f32s[1] - 0.5).abs() < 1e-6);
        assert!((f32s[2] + 1.0).abs() < 1e-6);

        let mut bytes = Vec::new();
        for s in raw {
            bytes.extend_from_slice(&s.to_le_bytes());
        }
        bytes.push(0xAA); // trailing odd byte ignored safely
        assert_eq!(pcm16_bytes_to_f32(&bytes), f32s);

        let words = vec![
            tinyasr::Word {
                text: "Привет".into(),
                start: 0.0,
                end: 0.4,
                join: false,
            },
            tinyasr::Word {
                text: ",".into(),
                start: 0.4,
                end: 0.5,
                join: true,
            },
            tinyasr::Word {
                text: "Docker".into(),
                start: 0.5,
                end: 1.0,
                join: false,
            },
        ];
        assert_eq!(join_tinyasr_words(&words), "Привет, Docker");
    }
}
