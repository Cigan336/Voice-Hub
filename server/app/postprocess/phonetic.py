from difflib import SequenceMatcher
import re


_CYR_TO_LAT = {
    "а": "a",
    "б": "b",
    "в": "v",
    "г": "g",
    "д": "d",
    "е": "e",
    "ё": "e",
    "ж": "zh",
    "з": "z",
    "и": "i",
    "й": "i",
    "к": "k",
    "л": "l",
    "м": "m",
    "н": "n",
    "о": "o",
    "п": "p",
    "р": "r",
    "с": "s",
    "т": "t",
    "у": "u",
    "ф": "f",
    "х": "h",
    "ц": "ts",
    "ч": "ch",
    "ш": "sh",
    "щ": "sh",
    "ъ": "",
    "ы": "i",
    "ь": "",
    "э": "e",
    "ю": "yu",
    "я": "ya",
}

# Spoken / STT phonetic variants for tricky IT terms, enabled only when canonical term is in glossary.
_PHONETIC_ALIASES: dict[str, tuple[str, ...]] = {
    "nginx": (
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
    ),
    "postgresql": ("postskl", "postsql", "postgressql", "postgre", "postgrew", "postgrewsql"),
    "docker-compose.yml": (
        "dokerkomposuml",
        "dokerkompostuml",
        "dokerkomposttochkauml",
        "dokerkomposyaml",
        "dokerkompostyaml",
        "dokerkomposttochkayaml",
    ),
    "docker-compose": ("dokerkompost", "dokerkompos"),
    "healthcheck": ("helchek", "helzchek", "helshek", "helthchek"),
    "merge conflict": ("merzhkonflikt", "merchkoflikt", "merzhkoflikt", "merzhkoflit"),
    "git pull": ("gitpul", "gitpool"),
    "kubernetes": ("kibernetes", "kibernes", "kibernet", "kubernetis", "kubernet"),
    "fastapi": ("fastapie", "fastappi", "fastap"),
    "gemini": ("gimini", "dzhimini", "jemini"),
    "gigaam": ("gigaam", "gigam"),
    "parakeet": ("parakit", "paraket"),
}

_MULTIWORD_ALIAS_TERMS = frozenset(
    {
        "nginx",
        "postgresql",
        "docker-compose.yml",
        "docker-compose",
        "healthcheck",
        "merge conflict",
        "git pull",
        "gigaam",
        "parakeet",
    }
)

_RUSSIAN_INFLECTION_RE = re.compile(
    r"(?:ный|ная|ное|ные|ного|ным|ных|ную|ному|ить|ать|овать|ться|ется|ются|ями|ами)$",
    flags=re.IGNORECASE,
)

_TOKEN_RE = re.compile(
    r"[A-Za-zА-Яа-яЁё0-9]+(?:[.\-_][A-Za-zА-Яа-яЁё0-9]+)*|[^A-Za-zА-Яа-яЁё0-9]+"
)
_WORD_TOKEN_RE = re.compile(r"^[A-Za-zА-Яа-яЁё0-9]+(?:[.\-_][A-Za-zА-Яа-яЁё0-9]+)*$")
_SAFE_JOIN_SEP_RE = re.compile(r"^[\s.\-]+$")


def parse_glossary(prompt: str | None = None, dictionary: dict[str, str] | None = None) -> list[str]:
    """Extract canonical IT terms from prompt string and dictionary values, preserving order."""
    seen: set[str] = set()
    terms: list[str] = []

    if prompt:
        for part in re.split(r"[,;\n]+", prompt):
            cleaned = part.strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                terms.append(cleaned)

    if dictionary:
        for val in dictionary.values():
            cleaned = str(val or "").strip()
            if cleaned and cleaned.lower() not in seen:
                seen.add(cleaned.lower())
                terms.append(cleaned)

    return terms


def phonetic_key(text: str) -> str:
    """Normalize Cyrillic and Latin text into a comparable phonetic skeleton."""
    s = (text or "").lower()
    out: list[str] = []
    for ch in s:
        if ch in _CYR_TO_LAT:
            out.append(_CYR_TO_LAT[ch])
        elif "a" <= ch <= "z" or "0" <= ch <= "9":
            out.append(ch)

    joined = "".join(out)
    # Common phonetic equivalences across EN/RU STT misrecognitions
    joined = joined.replace("ph", "f").replace("ck", "k").replace("qu", "kv")
    joined = joined.replace("ie", "i").replace("w", "v").replace("y", "i")
    joined = re.sub(r"c(?=[ei])", "s", joined)
    joined = joined.replace("c", "k")
    joined = joined.replace("j", "dzh").replace("x", "ks")
    # Collapse doubled letters (pp->p, ll->l, ss->s, etc.)
    joined = re.sub(r"([a-z0-9])\1+", r"\1", joined)
    return joined


def _consonant_skeleton(key: str) -> str:
    return re.sub(r"[aeiou0-9]", "", key)


def _is_match(cand_key: str, target_key: str, *, allow_fuzzy: bool = True) -> float:
    if not cand_key or not target_key:
        return 0.0
    if cand_key == target_key:
        return 1.0
    if not allow_fuzzy or len(target_key) < 5:
        return 0.0

    max_len = max(len(cand_key), len(target_key))
    min_len = min(len(cand_key), len(target_key))
    if len(target_key) <= 6:
        if max_len - min_len > 2:
            return 0.0
        threshold = 0.84
    else:
        if (max_len - min_len) / max_len > 0.35:
            return 0.0
        threshold = 0.78

    c_skel = _consonant_skeleton(cand_key)
    t_skel = _consonant_skeleton(target_key)
    if c_skel and t_skel:
        if c_skel[0] != t_skel[0] and cand_key[0] != target_key[0]:
            return 0.0
        if SequenceMatcher(None, c_skel, t_skel).ratio() < 0.60:
            return 0.0

    ratio = SequenceMatcher(None, cand_key, target_key).ratio()
    return ratio if ratio >= threshold else 0.0


def _build_entries(glossary: list[str]) -> tuple[list[tuple[str, str, bool]], list[tuple[str, str, bool]]]:
    """Return (single_word_entries, multi_word_entries) as (canonical, key, is_exact_alias)."""
    single_entries: list[tuple[str, str, bool]] = []
    multi_entries: list[tuple[str, str, bool]] = []

    for term in glossary:
        cleaned = term.strip()
        if not cleaned:
            continue
        low = cleaned.lower()
        t_key = phonetic_key(cleaned)
        is_multi = (" " in cleaned) or (low in _MULTIWORD_ALIAS_TERMS)

        if len(t_key) >= 5:
            single_entries.append((cleaned, t_key, False))
        if is_multi and len(t_key) >= 4:
            multi_entries.append((cleaned, t_key, False))

        for alias_key in _PHONETIC_ALIASES.get(low, ()):
            norm_alias = phonetic_key(alias_key)
            single_entries.append((cleaned, norm_alias, True))
            if is_multi:
                multi_entries.append((cleaned, norm_alias, True))

    return single_entries, multi_entries


def _best_canonical(
    candidate_raw: str,
    entries: list[tuple[str, str, bool]],
    *,
    is_single_word: bool,
    canonical_lower: set[str],
) -> str | None:
    if is_single_word and _RUSSIAN_INFLECTION_RE.search(candidate_raw):
        return None
    if candidate_raw.lower() in canonical_lower:
        return None
    cand_key = phonetic_key(candidate_raw)
    if len(cand_key) < 4:
        return None

    best_score = 0.0
    best_term: str | None = None
    for canonical, target_key, exact_only in entries:
        score = _is_match(cand_key, target_key, allow_fuzzy=not exact_only)
        if score > best_score:
            best_score = score
            best_term = canonical

    if best_term is not None and candidate_raw.lower() == best_term.lower():
        return None
    return best_term


def apply_phonetic_glossary(text: str, glossary: list[str] | None) -> str:
    """Replace phonetically mangled IT terms in text using a personal glossary."""
    if not text or not glossary:
        return text

    single_entries, multi_entries = _build_entries(glossary)
    if not single_entries and not multi_entries:
        return text
    canonical_lower = {term.strip().lower() for term in glossary if term and term.strip()}

    parts = _TOKEN_RE.findall(text)
    if not parts:
        return text

    word_indices = [idx for idx, tok in enumerate(parts) if _WORD_TOKEN_RE.match(tok)]
    if not word_indices:
        return text

    # Build quick lookup from position in `parts` -> position in `word_indices`
    out: list[str] = []
    wi = 0
    pi = 0
    while pi < len(parts):
        if wi < len(word_indices) and pi == word_indices[wi]:
            matched = False
            # Try window sizes 3 -> 2 for multi-word terms/aliases across safe separators
            for window in (3, 2):
                if wi + window <= len(word_indices) and multi_entries:
                    start_pi = word_indices[wi]
                    end_pi = word_indices[wi + window - 1]
                    seps_ok = all(
                        _SAFE_JOIN_SEP_RE.match(parts[word_indices[wi + k] + 1])
                        for k in range(window - 1)
                        if word_indices[wi + k] + 1 < word_indices[wi + k + 1]
                    )
                    if seps_ok:
                        span_raw = "".join(parts[start_pi : end_pi + 1])
                        replacement = _best_canonical(
                            span_raw,
                            multi_entries,
                            is_single_word=False,
                            canonical_lower=canonical_lower,
                        )
                        if replacement is not None:
                            out.append(replacement)
                            pi = end_pi + 1
                            wi += window
                            matched = True
                            break
            if matched:
                continue

            # Try single-word match
            tok = parts[pi]
            replacement = _best_canonical(
                tok,
                single_entries,
                is_single_word=True,
                canonical_lower=canonical_lower,
            )
            out.append(replacement if replacement is not None else tok)
            pi += 1
            wi += 1
        else:
            out.append(parts[pi])
            pi += 1

    return "".join(out)
