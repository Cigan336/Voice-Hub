import struct
import pytest

from app.postprocess.deterministic import apply_deterministic_cleanup
from app.postprocess.llm import LLMPostProcessor
from app.postprocess.phonetic import apply_phonetic_glossary, parse_glossary, phonetic_key
from app.stt.tinyasr_provider import TinyASRRealtimeStreamer, TinyASRSTTProvider


GLOSSARY = [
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


def test_phonetic_glossary_fixes_real_dictation_terms():
    raw = (
        "Какого хуя end гingx или Энд Гингс не работает? "
        "Проверь докеркомпос. умл, а также мерчкофликт и хелл-чек. "
        "Наш FastAppie и кибернес с пост с QL, да и Cubernetes и PostGrew с Gимини!"
    )
    out = apply_phonetic_glossary(raw, GLOSSARY)

    assert "Nginx" in out
    assert out.count("Nginx") == 2
    assert "docker-compose.yml" in out
    assert "merge conflict" in out
    assert "healthcheck" in out
    assert "FastAPI" in out
    assert out.count("Kubernetes") == 2
    assert out.count("PostgreSQL") == 2
    assert "Gemini" in out


def test_phonetic_glossary_preserves_profanity_russian_words_and_short_tokens():
    raw = "Блять, ну что за хуйня, купит ноут под код, докерный образ привет работать пиздец сука"
    out = apply_phonetic_glossary(raw, GLOSSARY)
    assert out == raw


def test_deterministic_cleanup_preserves_filenames_and_domains():
    text = "Проверь config.json, docker-compose.yml, error.log и api.myproject.local/status, привет.как дела"
    out = apply_deterministic_cleanup(text, glossary=GLOSSARY)
    assert "config.json" in out
    assert "docker-compose.yml" in out
    assert "error.log" in out
    assert "api.myproject.local/status" in out
    assert "привет. как дела" in out


def test_parse_glossary_merges_prompt_and_dictionary():
    merged = parse_glossary("Nginx, Kubernetes", {"докер": "Docker", "нжинкс": "Nginx"})
    assert merged == ["Nginx", "Kubernetes", "Docker"]
    assert phonetic_key("докеркомпос. умл") == "dokerkomposuml"


@pytest.mark.asyncio
async def test_tinyasr_streamer_applies_phonetic_glossary():
    class FakeSessionProvider(TinyASRSTTProvider):
        def __init__(self) -> None:
            self.lib_path = ""
            self.model_path = ""
            self.vad_path = ""
            self.threads = 1
            self.beam = 4
            self.default_language = "ru"
            self._lib = None
            self._models = 1
            self.supported_langs = ["en", "ru", "uk"]
            self.version = 6
            self.is_configured = True
            self.load_error = None

        def create_session(self, language: str | None = None) -> int:
            return 7

        def push_session(self, session: int, samples) -> list[dict]:
            return [
                {"type": "partial", "open": [{"text": "упал"}], "tail": [{"text": "кибернес"}]},
                {"type": "commit", "words": [{"text": "Упал"}, {"text": "кибернес,"}, {"text": "и"}, {"text": "FastAppie."}]},
            ]

        def finish_session(self, session: int) -> list[dict]:
            return []

        def free_session(self, session: int | None) -> None:
            pass

    events: list[dict] = []
    streamer = TinyASRRealtimeStreamer(
        provider=FakeSessionProvider(),
        llm_processor=LLMPostProcessor(base_url="https://fake", api_key="", model="m"),
        profile="raw",
        language="ru",
        prompt="Kubernetes, FastAPI",
        emit=events.append,
    )
    await streamer.start()
    await streamer.feed_pcm(struct.pack("<4h", 10, 20, 30, 40))
    done = await streamer.finalize()

    assert events[0] == {"type": "partial", "text": "упал Kubernetes"}
    assert events[1] == {"type": "commit", "text": "Упал Kubernetes, и FastAPI."}
    assert done == "Упал Kubernetes, и FastAPI."
