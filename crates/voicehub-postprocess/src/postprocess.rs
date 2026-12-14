use std::collections::HashMap;
use std::sync::OnceLock;

use fancy_regex::Regex as FancyRegex;
use regex::Regex;

use crate::phonetic::apply_phonetic_glossary;

fn re_multi_spaces() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"[ \t]{2,}").expect("valid multi spaces regex"))
}

fn re_space_before_punct() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\s+([,.;:!?])").expect("valid space before punct regex"))
}

fn re_space_after_punct() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r#"([,;!?:])([^\s\d"'»)\]/\\])"#).expect("valid space after punct regex")
    })
}

fn re_space_after_dot_non_alnum() -> &'static FancyRegex {
    static RE: OnceLock<FancyRegex> = OnceLock::new();
    RE.get_or_init(|| {
        FancyRegex::new(r#"(?<![A-Za-z0-9])\.([^\s\d"'»)\]/\\])"#)
            .expect("valid dot non-alnum lookbehind regex")
    })
}

fn re_space_after_dot_cyrillic() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"\.([А-Яа-яЁё])").expect("valid dot cyrillic regex"))
}

pub fn apply_replacements(text: &str, mapping: &[(String, String)]) -> String {
    if text.is_empty() || mapping.is_empty() {
        return text.to_string();
    }

    let mut entries: Vec<(&str, &str)> = mapping
        .iter()
        .filter_map(|(k, v)| {
            let trimmed = k.trim();
            if trimmed.is_empty() {
                None
            } else {
                Some((trimmed, v.as_str()))
            }
        })
        .collect();

    if entries.is_empty() {
        return text.to_string();
    }

    // Sort longest phrases first so multi-word snippets match before single words.
    entries.sort_by(|a, b| b.0.chars().count().cmp(&a.0.chars().count()));

    let mut lower_map: HashMap<String, String> = HashMap::with_capacity(entries.len());
    let mut alts: Vec<String> = Vec::with_capacity(entries.len());
    for (k, v) in entries {
        lower_map.insert(k.to_lowercase(), v.to_string());
        alts.push(regex::escape(k));
    }

    let pattern_str = format!(r"(?iu)(?<!\w)({})(?!\w)", alts.join("|"));
    let Ok(re) = FancyRegex::new(&pattern_str) else {
        return text.to_string();
    };

    re.replace_all(text, |caps: &fancy_regex::Captures| {
        let matched = caps.get(1).map(|m| m.as_str()).unwrap_or("");
        lower_map
            .get(&matched.to_lowercase())
            .cloned()
            .unwrap_or_else(|| matched.to_string())
    })
    .into_owned()
}

pub fn normalize_typography(text: &str) -> String {
    if text.is_empty() {
        return String::new();
    }
    let s1 = re_multi_spaces().replace_all(text, " ");
    let s2 = re_space_before_punct().replace_all(&s1, "$1");
    let s3 = re_space_after_punct().replace_all(&s2, "$1 $2");
    let s4 = re_space_after_dot_non_alnum()
        .replace_all(&s3, ". $1")
        .into_owned();
    let s5 = re_space_after_dot_cyrillic().replace_all(&s4, ". $1");
    s5.trim().to_string()
}

pub fn apply_deterministic_cleanup(
    text: &str,
    dictionary: Option<&[(String, String)]>,
    snippets: Option<&[(String, String)]>,
    glossary: Option<&[String]>,
) -> String {
    let mut result = text.to_string();
    if let Some(snips) = snippets {
        if !snips.is_empty() {
            result = apply_replacements(&result, snips);
        }
    }
    if let Some(dict) = dictionary {
        if !dict.is_empty() {
            result = apply_replacements(&result, dict);
        }
    }
    if let Some(gl) = glossary {
        if !gl.is_empty() {
            result = apply_phonetic_glossary(&result, Some(gl));
        }
    }
    normalize_typography(&result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dictionary_and_snippets_word_boundaries() {
        let text = "я использую докер и фастапи на хоумсервер , а ещё мой сервер работает";
        let dictionary = vec![
            ("докер".to_string(), "Docker".to_string()),
            ("фастапи".to_string(), "FastAPI".to_string()),
            ("хоумсервер".to_string(), "my-server".to_string()),
        ];
        let snippets = vec![("мой сервер".to_string(), "10.0.0.1".to_string())];
        let out = apply_deterministic_cleanup(text, Some(&dictionary), Some(&snippets), None);
        assert_eq!(
            out,
            "я использую Docker и FastAPI на my-server, а ещё 10.0.0.1 работает"
        );
    }

    #[test]
    fn dictionary_does_not_corrupt_substrings() {
        let text = "докерный и докер";
        let dictionary = vec![("докер".to_string(), "Docker".to_string())];
        let out = apply_deterministic_cleanup(text, Some(&dictionary), None, None);
        assert_eq!(out, "докерный и Docker");
    }

    #[test]
    fn preserves_filenames_and_domains() {
        let text = "Проверь config.json, docker-compose.yml, error.log и api.myproject.local/status, привет.как дела";
        let glossary: Vec<String> = ["docker-compose.yml", "Docker"]
            .into_iter()
            .map(String::from)
            .collect();
        let out = apply_deterministic_cleanup(text, None, None, Some(&glossary));
        assert!(out.contains("config.json"));
        assert!(out.contains("docker-compose.yml"));
        assert!(out.contains("error.log"));
        assert!(out.contains("api.myproject.local/status"));
        assert!(out.contains("привет. как дела"));
    }
}
