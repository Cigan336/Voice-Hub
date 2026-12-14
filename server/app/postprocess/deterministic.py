import re

from app.postprocess.phonetic import apply_phonetic_glossary


def _apply_replacements(text: str, mapping: dict[str, str]) -> str:
    if not text or not mapping:
        return text
    # Sort longest phrases first so multi-word snippets match before single words.
    keys = sorted((k for k in mapping if k and k.strip()), key=len, reverse=True)
    if not keys:
        return text
    lower_map = {k.strip().lower(): mapping[k] for k in keys}
    pattern = re.compile(
        r"(?<!\w)(" + "|".join(re.escape(k.strip()) for k in keys) + r")(?!\w)",
        flags=re.IGNORECASE | re.UNICODE,
    )
    return pattern.sub(lambda m: lower_map.get(m.group(1).lower(), m.group(1)), text)


def _normalize_typography(text: str) -> str:
    if not text:
        return ""
    cleaned = re.sub(r"[ \t]{2,}", " ", text)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    cleaned = re.sub(r"([,;!?:])([^\s\d\"'»)\]/\\])", r"\1 \2", cleaned)
    cleaned = re.sub(r"(?<![A-Za-z0-9])\.([^\s\d\"'»)\]/\\])", r". \1", cleaned)
    cleaned = re.sub(r"\.([А-Яа-яЁё])", r". \1", cleaned)
    return cleaned.strip()


def apply_deterministic_cleanup(
    text: str,
    dictionary: dict[str, str] | None = None,
    snippets: dict[str, str] | None = None,
    glossary: list[str] | None = None,
) -> str:
    result = text or ""
    if snippets:
        result = _apply_replacements(result, snippets)
    if dictionary:
        result = _apply_replacements(result, dictionary)
    if glossary:
        result = apply_phonetic_glossary(result, glossary)
    return _normalize_typography(result)
