use std::collections::{HashMap, HashSet};
use std::sync::OnceLock;

use regex::Regex;

fn cyr_to_lat(ch: char) -> Option<&'static str> {
    match ch {
        'а' => Some("a"),
        'б' => Some("b"),
        'в' => Some("v"),
        'г' => Some("g"),
        'д' => Some("d"),
        'е' | 'ё' => Some("e"),
        'ж' => Some("zh"),
        'з' => Some("z"),
        'и' | 'й' => Some("i"),
        'к' => Some("k"),
        'л' => Some("l"),
        'м' => Some("m"),
        'н' => Some("n"),
        'о' => Some("o"),
        'п' => Some("p"),
        'р' => Some("r"),
        'с' => Some("s"),
        'т' => Some("t"),
        'у' => Some("u"),
        'ф' => Some("f"),
        'х' => Some("h"),
        'ц' => Some("ts"),
        'ч' => Some("ch"),
        'ш' | 'щ' => Some("sh"),
        'ъ' | 'ь' => Some(""),
        'ы' => Some("i"),
        'э' => Some("e"),
        'ю' => Some("yu"),
        'я' => Some("ya"),
        _ => None,
    }
}

fn phonetic_aliases(term_lower: &str) -> &'static [&'static str] {
    match term_lower {
        "nginx" => &[
            "endginx",
            "endgingks",
            "endgings",
            "engingks",
            "engings",
            "enginks",
            "ndzhinks",
            "enzhinks",
            "ndginks",
            "nginks",
        ],
        "postgresql" => &[
            "postskl",
            "postsql",
            "postgressql",
            "postgre",
            "postgrew",
            "postgrewsql",
        ],
        "docker-compose.yml" => &[
            "dokerkomposuml",
            "dokerkompostuml",
            "dokerkomposttochkauml",
            "dokerkomposyaml",
            "dokerkompostyaml",
            "dokerkomposttochkayaml",
        ],
        "docker-compose" => &["dokerkompost", "dokerkompos"],
        "healthcheck" => &["helchek", "helzchek", "helshek", "helthchek"],
        "merge conflict" => &[
            "merzhkonflikt",
            "merchkoflikt",
            "merzhkoflikt",
            "merzhkoflit",
        ],
        "git pull" => &["gitpul", "gitpool"],
        "kubernetes" => &[
            "kibernetes",
            "kibernes",
            "kibernet",
            "kubernetis",
            "kubernet",
        ],
        "fastapi" => &["fastapie", "fastappi", "fastap"],
        "gemini" => &["gimini", "dzhimini", "jemini"],
        "gigaam" => &["gigaam", "gigam"],
        "parakeet" => &["parakit", "paraket"],
        _ => &[],
    }
}

fn is_multiword_alias_term(term_lower: &str) -> bool {
    matches!(
        term_lower,
        "nginx"
            | "postgresql"
            | "docker-compose.yml"
            | "docker-compose"
            | "healthcheck"
            | "merge conflict"
            | "git pull"
            | "gigaam"
            | "parakeet"
    )
}

fn re_prompt_split() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"[,;\n]+").expect("valid prompt split regex"))
}

fn re_russian_inflection() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(
            r"(?i)(?:ный|ная|ное|ные|ного|ным|ных|ную|ному|ить|ать|овать|ться|ется|ются|ями|ами)$",
        )
        .expect("valid inflection regex")
    })
}

fn re_token() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"[A-Za-zА-Яа-яЁё0-9]+(?:[.\-_][A-Za-zА-Яа-яЁё0-9]+)*|[^A-Za-zА-Яа-яЁё0-9]+")
            .expect("valid token regex")
    })
}

fn re_word_token() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| {
        Regex::new(r"^[A-Za-zА-Яа-яЁё0-9]+(?:[.\-_][A-Za-zА-Яа-яЁё0-9]+)*$")
            .expect("valid word token regex")
    })
}

fn re_safe_join_sep() -> &'static Regex {
    static RE: OnceLock<Regex> = OnceLock::new();
    RE.get_or_init(|| Regex::new(r"^[\s.\-]+$").expect("valid safe join sep regex"))
}

/// Extract canonical IT terms from prompt string and dictionary values, preserving order.
pub fn parse_glossary(
    prompt: Option<&str>,
    dictionary: Option<&[(String, String)]>,
) -> Vec<String> {
    let mut seen: HashSet<String> = HashSet::new();
    let mut terms: Vec<String> = Vec::new();

    if let Some(p) = prompt {
        if !p.is_empty() {
            for part in re_prompt_split().split(p) {
                let cleaned = part.trim();
                if !cleaned.is_empty() {
                    let low = cleaned.to_lowercase();
                    if seen.insert(low) {
                        terms.push(cleaned.to_string());
                    }
                }
            }
        }
    }

    if let Some(dict) = dictionary {
        for (_k, v) in dict {
            let cleaned = v.trim();
            if !cleaned.is_empty() {
                let low = cleaned.to_lowercase();
                if seen.insert(low) {
                    terms.push(cleaned.to_string());
                }
            }
        }
    }

    terms
}

/// Normalize Cyrillic and Latin text into a comparable phonetic skeleton.
pub fn phonetic_key(text: &str) -> String {
    let lower = text.to_lowercase();
    let mut out = String::with_capacity(lower.len());
    for ch in lower.chars() {
        if let Some(lat) = cyr_to_lat(ch) {
            out.push_str(lat);
        } else if ch.is_ascii_lowercase() || ch.is_ascii_digit() {
            out.push(ch);
        }
    }

    let joined = out
        .replace("ph", "f")
        .replace("ck", "k")
        .replace("qu", "kv")
        .replace("ie", "i")
        .replace('w', "v")
        .replace('y', "i");

    // c followed by e or i -> s, otherwise c -> k
    let bytes = joined.as_bytes();
    let mut c_fixed = String::with_capacity(bytes.len());
    for i in 0..bytes.len() {
        let b = bytes[i];
        if b == b'c' {
            let next = bytes.get(i + 1).copied();
            if next == Some(b'e') || next == Some(b'i') {
                c_fixed.push('s');
            } else {
                c_fixed.push('k');
            }
        } else {
            c_fixed.push(b as char);
        }
    }

    let replaced = c_fixed.replace('j', "dzh").replace('x', "ks");

    // Collapse consecutive duplicate ASCII alphanumeric chars.
    let mut dedup = String::with_capacity(replaced.len());
    let mut prev: Option<char> = None;
    for ch in replaced.chars() {
        if (ch.is_ascii_lowercase() || ch.is_ascii_digit()) && prev == Some(ch) {
            continue;
        }
        dedup.push(ch);
        prev = Some(ch);
    }
    dedup
}

fn consonant_skeleton(key: &str) -> String {
    key.chars()
        .filter(|&c| !matches!(c, 'a' | 'e' | 'i' | 'o' | 'u' | '0'..='9'))
        .collect()
}

/// Exact port of Python `difflib.SequenceMatcher(None, a, b).ratio()`.
fn sequence_matcher_ratio(a: &[char], b: &[char]) -> f64 {
    let total = a.len() + b.len();
    if total == 0 {
        return 1.0;
    }
    if a.is_empty() || b.is_empty() {
        return 0.0;
    }

    let mut matches = 0usize;
    let mut queue: Vec<(usize, usize, usize, usize)> = vec![(0, a.len(), 0, b.len())];

    while let Some((alo, ahi, blo, bhi)) = queue.pop() {
        let (i, j, k) = find_longest_match(a, b, alo, ahi, blo, bhi);
        if k > 0 {
            matches += k;
            if alo < i && blo < j {
                queue.push((alo, i, blo, j));
            }
            if i + k < ahi && j + k < bhi {
                queue.push((i + k, ahi, j + k, bhi));
            }
        }
    }

    (2.0 * matches as f64) / (total as f64)
}

fn find_longest_match(
    a: &[char],
    b: &[char],
    alo: usize,
    ahi: usize,
    blo: usize,
    bhi: usize,
) -> (usize, usize, usize) {
    let mut b2j: HashMap<char, Vec<usize>> = HashMap::new();
    for (j, &ch) in b.iter().enumerate().take(bhi).skip(blo) {
        b2j.entry(ch).or_default().push(j);
    }

    let mut best_i = alo;
    let mut best_j = blo;
    let mut best_size = 0usize;
    let mut j2len: HashMap<usize, usize> = HashMap::new();

    for (i, &ch) in a.iter().enumerate().take(ahi).skip(alo) {
        let mut new_j2len: HashMap<usize, usize> = HashMap::new();
        if let Some(js) = b2j.get(&ch) {
            for &j in js {
                if j < blo {
                    continue;
                }
                if j >= bhi {
                    break;
                }
                let prev = j
                    .checked_sub(1)
                    .and_then(|pj| j2len.get(&pj))
                    .copied()
                    .unwrap_or(0);
                let k = prev + 1;
                new_j2len.insert(j, k);
                if k > best_size {
                    best_i = i + 1 - k;
                    best_j = j + 1 - k;
                    best_size = k;
                }
            }
        }
        j2len = new_j2len;
    }

    (best_i, best_j, best_size)
}

fn is_match(cand_key: &str, target_key: &str, allow_fuzzy: bool) -> f64 {
    if cand_key.is_empty() || target_key.is_empty() {
        return 0.0;
    }
    if cand_key == target_key {
        return 1.0;
    }
    let target_len = target_key.chars().count();
    if !allow_fuzzy || target_len < 5 {
        return 0.0;
    }

    let cand_len = cand_key.chars().count();
    let max_len = cand_len.max(target_len);
    let min_len = cand_len.min(target_len);

    let threshold = if target_len <= 6 {
        if max_len - min_len > 2 {
            return 0.0;
        }
        0.84
    } else {
        if (max_len - min_len) as f64 / (max_len as f64) > 0.35 {
            return 0.0;
        }
        0.78
    };

    let c_skel_str = consonant_skeleton(cand_key);
    let t_skel_str = consonant_skeleton(target_key);
    if !c_skel_str.is_empty() && !t_skel_str.is_empty() {
        let c_skel: Vec<char> = c_skel_str.chars().collect();
        let t_skel: Vec<char> = t_skel_str.chars().collect();
        let cand_first = cand_key.chars().next();
        let target_first = target_key.chars().next();
        if c_skel[0] != t_skel[0] && cand_first != target_first {
            return 0.0;
        }
        if sequence_matcher_ratio(&c_skel, &t_skel) < 0.60 {
            return 0.0;
        }
    }

    let c_chars: Vec<char> = cand_key.chars().collect();
    let t_chars: Vec<char> = target_key.chars().collect();
    let ratio = sequence_matcher_ratio(&c_chars, &t_chars);
    if ratio >= threshold { ratio } else { 0.0 }
}

struct GlossaryEntry {
    canonical: String,
    key: String,
    exact_only: bool,
}

fn build_entries(glossary: &[String]) -> (Vec<GlossaryEntry>, Vec<GlossaryEntry>) {
    let mut single_entries = Vec::new();
    let mut multi_entries = Vec::new();

    for term in glossary {
        let cleaned = term.trim();
        if cleaned.is_empty() {
            continue;
        }
        let low = cleaned.to_lowercase();
        let t_key = phonetic_key(cleaned);
        let t_key_len = t_key.chars().count();
        let is_multi = cleaned.contains(' ') || is_multiword_alias_term(&low);

        if t_key_len >= 5 {
            single_entries.push(GlossaryEntry {
                canonical: cleaned.to_string(),
                key: t_key.clone(),
                exact_only: false,
            });
        }
        if is_multi && t_key_len >= 4 {
            multi_entries.push(GlossaryEntry {
                canonical: cleaned.to_string(),
                key: t_key,
                exact_only: false,
            });
        }

        for &alias_key in phonetic_aliases(&low) {
            let norm_alias = phonetic_key(alias_key);
            single_entries.push(GlossaryEntry {
                canonical: cleaned.to_string(),
                key: norm_alias.clone(),
                exact_only: true,
            });
            if is_multi {
                multi_entries.push(GlossaryEntry {
                    canonical: cleaned.to_string(),
                    key: norm_alias,
                    exact_only: true,
                });
            }
        }
    }

    (single_entries, multi_entries)
}

fn best_canonical(
    candidate_raw: &str,
    entries: &[GlossaryEntry],
    is_single_word: bool,
    canonical_lower: &HashSet<String>,
) -> Option<String> {
    if is_single_word && re_russian_inflection().is_match(candidate_raw) {
        return None;
    }
    let cand_low = candidate_raw.to_lowercase();
    if canonical_lower.contains(&cand_low) {
        return None;
    }
    let cand_key = phonetic_key(candidate_raw);
    if cand_key.chars().count() < 4 {
        return None;
    }

    let mut best_score = 0.0f64;
    let mut best_term: Option<&str> = None;
    for entry in entries {
        let score = is_match(&cand_key, &entry.key, !entry.exact_only);
        if score > best_score {
            best_score = score;
            best_term = Some(&entry.canonical);
        }
    }

    if let Some(term) = best_term {
        if cand_low == term.to_lowercase() {
            return None;
        }
        return Some(term.to_string());
    }
    None
}

/// Replace phonetically mangled IT terms in text using a personal glossary.
pub fn apply_phonetic_glossary(text: &str, glossary: Option<&[String]>) -> String {
    let Some(glossary) = glossary else {
        return text.to_string();
    };
    if text.is_empty() || glossary.is_empty() {
        return text.to_string();
    }

    let (single_entries, multi_entries) = build_entries(glossary);
    if single_entries.is_empty() && multi_entries.is_empty() {
        return text.to_string();
    }

    let canonical_lower: HashSet<String> = glossary
        .iter()
        .map(|t| t.trim())
        .filter(|t| !t.is_empty())
        .map(|t| t.to_lowercase())
        .collect();

    let parts: Vec<&str> = re_token().find_iter(text).map(|m| m.as_str()).collect();
    if parts.is_empty() {
        return text.to_string();
    }

    let word_indices: Vec<usize> = parts
        .iter()
        .enumerate()
        .filter_map(|(idx, tok)| {
            if re_word_token().is_match(tok) {
                Some(idx)
            } else {
                None
            }
        })
        .collect();
    if word_indices.is_empty() {
        return text.to_string();
    }

    let mut out: Vec<String> = Vec::with_capacity(parts.len());
    let mut wi = 0usize;
    let mut pi = 0usize;

    while pi < parts.len() {
        if wi < word_indices.len() && pi == word_indices[wi] {
            let mut matched = false;
            for window in [3usize, 2usize] {
                if wi + window <= word_indices.len() && !multi_entries.is_empty() {
                    let start_pi = word_indices[wi];
                    let end_pi = word_indices[wi + window - 1];
                    let seps_ok = (0..(window - 1)).all(|k| {
                        let sep_idx = word_indices[wi + k] + 1;
                        if sep_idx < word_indices[wi + k + 1] {
                            re_safe_join_sep().is_match(parts[sep_idx])
                        } else {
                            true
                        }
                    });
                    if seps_ok {
                        let span_raw: String = parts[start_pi..=end_pi].concat();
                        if let Some(replacement) =
                            best_canonical(&span_raw, &multi_entries, false, &canonical_lower)
                        {
                            out.push(replacement);
                            pi = end_pi + 1;
                            wi += window;
                            matched = true;
                            break;
                        }
                    }
                }
            }
            if matched {
                continue;
            }

            let tok = parts[pi];
            if let Some(replacement) = best_canonical(tok, &single_entries, true, &canonical_lower)
            {
                out.push(replacement);
            } else {
                out.push(tok.to_string());
            }
            pi += 1;
            wi += 1;
        } else {
            out.push(parts[pi].to_string());
            pi += 1;
        }
    }

    out.concat()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_glossary() -> Vec<String> {
        [
            "Docker",
            "docker-compose.yml",
            "docker-compose",
            "Nginx",
            "Kubernetes",
            "PostgreSQL",
            "FastAPI",
            "merge conflict",
            "healthcheck",
            "git pull",
            "Gemini",
            "GigaAM",
            "Parakeet",
            "Redis",
            "Python",
            "SSH",
        ]
        .into_iter()
        .map(String::from)
        .collect()
    }

    #[test]
    fn fixes_real_dictation_terms() {
        let raw = "Какого хуя end гingx или Энд Гингс не работает? \
Проверь докеркомпос. умл, а также мерчкофликт и хелл-чек. \
Наш FastAppie и кибернес с пост с QL, да и Cubernetes и PostGrew с Gимини!";
        let out = apply_phonetic_glossary(raw, Some(&sample_glossary()));

        assert_eq!(out.matches("Nginx").count(), 2);
        assert!(out.contains("docker-compose.yml"));
        assert!(out.contains("merge conflict"));
        assert!(out.contains("healthcheck"));
        assert!(out.contains("FastAPI"));
        assert_eq!(out.matches("Kubernetes").count(), 2);
        assert_eq!(out.matches("PostgreSQL").count(), 2);
        assert!(out.contains("Gemini"));
    }

    #[test]
    fn preserves_profanity_russian_words_and_short_tokens() {
        let raw = "Блять, ну что за хуйня, купит ноут под код, докерный образ привет работать пиздец сука";
        let out = apply_phonetic_glossary(raw, Some(&sample_glossary()));
        assert_eq!(out, raw);
    }

    #[test]
    fn parse_glossary_merges_prompt_and_dictionary() {
        let dict = vec![
            ("докер".to_string(), "Docker".to_string()),
            ("нжинкс".to_string(), "Nginx".to_string()),
        ];
        let merged = parse_glossary(Some("Nginx, Kubernetes"), Some(&dict));
        assert_eq!(merged, vec!["Nginx", "Kubernetes", "Docker"]);
        assert_eq!(phonetic_key("докеркомпос. умл"), "dokerkomposuml");
    }
}
