//! The Rust port of `server/app/postprocess/` delegating to `voicehub_core`.

#![forbid(unsafe_code)]

use serde_json::Value;

fn is_py_falsy(val: &Value) -> bool {
    match val {
        Value::Null => true,
        Value::Bool(b) => !*b,
        Value::Number(n) => n.as_f64() == Some(0.0),
        Value::String(s) => s.is_empty(),
        Value::Array(a) => a.is_empty(),
        Value::Object(m) => m.is_empty(),
    }
}

fn py_str(val: &Value) -> String {
    match val {
        Value::Null => "None".to_string(),
        Value::Bool(true) => "True".to_string(),
        Value::Bool(false) => "False".to_string(),
        Value::Number(n) => n.to_string(),
        Value::String(s) => s.clone(),
        Value::Array(arr) => {
            let inner: Vec<String> = arr.iter().map(py_repr).collect();
            format!("[{}]", inner.join(", "))
        }
        Value::Object(map) => {
            let inner: Vec<String> = map
                .iter()
                .map(|(k, v)| format!("{}: {}", py_repr_str(k), py_repr(v)))
                .collect();
            format!("{{{}}}", inner.join(", "))
        }
    }
}

fn py_repr_str(s: &str) -> String {
    if s.contains('\'') && !s.contains('"') {
        format!("\"{s}\"")
    } else {
        let escaped = s.replace('\\', "\\\\").replace('\'', "\\'");
        format!("'{escaped}'")
    }
}

fn py_repr(val: &Value) -> String {
    match val {
        Value::String(s) => py_repr_str(s),
        _ => py_str(val),
    }
}

fn extract_replacements_map(value: Option<Value>) -> Result<Option<Vec<(String, String)>>, String> {
    let Some(val) = value else {
        return Ok(None);
    };
    if is_py_falsy(&val) {
        return Ok(None);
    }
    match val {
        Value::Object(map) => {
            let mut pairs = Vec::with_capacity(map.len());
            for (k, v) in map {
                if let Value::String(s) = v {
                    pairs.push((k, s));
                }
            }
            Ok(Some(pairs))
        }
        Value::Bool(true) => Err("TypeError: 'bool' object is not iterable".to_string()),
        Value::Number(_) => Err("TypeError: 'int' object is not iterable".to_string()),
        Value::String(_) => {
            Err("TypeError: string indices must be integers, not 'str'".to_string())
        }
        Value::Array(arr) => {
            for item in &arr {
                match item {
                    Value::String(_) => {}
                    Value::Bool(false) | Value::Null => {}
                    Value::Number(n) if n.as_f64() == Some(0.0) => {}
                    _ => return Err("AttributeError: object has no attribute 'strip'".to_string()),
                }
            }
            if arr
                .iter()
                .any(|x| matches!(x, Value::String(s) if !s.trim().is_empty()))
            {
                Err("TypeError: list indices must be integers or slices, not str".to_string())
            } else {
                Ok(Some(Vec::new()))
            }
        }
        Value::Bool(false) | Value::Null => Ok(None),
    }
}

fn extract_glossary_dict(value: Option<Value>) -> Result<Option<Vec<(String, String)>>, String> {
    let Some(val) = value else {
        return Ok(None);
    };
    if is_py_falsy(&val) {
        return Ok(None);
    }
    match val {
        Value::Object(map) => {
            let mut pairs = Vec::with_capacity(map.len());
            for (k, v) in map {
                let s = if is_py_falsy(&v) {
                    String::new()
                } else {
                    py_str(&v)
                };
                pairs.push((k, s));
            }
            Ok(Some(pairs))
        }
        Value::Bool(_) => {
            Err("AttributeError: 'bool' object has no attribute 'values'".to_string())
        }
        Value::String(_) => {
            Err("AttributeError: 'str' object has no attribute 'values'".to_string())
        }
        Value::Array(_) => {
            Err("AttributeError: 'list' object has no attribute 'values'".to_string())
        }
        Value::Number(_) => {
            Err("AttributeError: 'int' object has no attribute 'values'".to_string())
        }
        Value::Null => Ok(None),
    }
}

/// Port of `apply_deterministic_cleanup` (`server/app/postprocess/deterministic.py:32`).
pub fn apply_deterministic_cleanup(
    text: String,
    dictionary: Option<Value>,
    snippets: Option<Value>,
    glossary: Option<Vec<String>>,
) -> Result<String, String> {
    let snips = extract_replacements_map(snippets)?;
    let dict = extract_replacements_map(dictionary)?;
    Ok(
        voicehub_postprocess::postprocess::apply_deterministic_cleanup(
            &text,
            dict.as_deref(),
            snips.as_deref(),
            glossary.as_deref(),
        ),
    )
}

/// Port of `parse_glossary` (`server/app/postprocess/phonetic.py:101`).
pub fn parse_glossary(
    prompt: Option<String>,
    dictionary: Option<Value>,
) -> Result<Vec<String>, String> {
    let dict = extract_glossary_dict(dictionary)?;
    Ok(voicehub_postprocess::phonetic::parse_glossary(
        prompt.as_deref(),
        dict.as_deref(),
    ))
}

/// Port of `phonetic_key` (`server/app/postprocess/phonetic.py:123`).
pub fn phonetic_key(text: String) -> Result<String, String> {
    Ok(voicehub_postprocess::phonetic::phonetic_key(&text))
}

/// Port of `apply_phonetic_glossary` (`server/app/postprocess/phonetic.py:235`).
pub fn apply_phonetic_glossary(
    text: String,
    glossary: Option<Vec<String>>,
) -> Result<String, String> {
    Ok(voicehub_postprocess::phonetic::apply_phonetic_glossary(
        &text,
        glossary.as_deref(),
    ))
}
