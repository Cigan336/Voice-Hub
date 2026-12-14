from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    api_token: str = "dev-token"

    deepgram_api_key: str = ""
    deepgram_model: str = "nova-3"
    deepgram_language: str = "multi"
    deepgram_timeout_sec: float = 20.0

    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_stt_model: str = "whisper-large-v3-turbo"
    groq_timeout_sec: float = 20.0

    tinyasr_lib_path: str = "/opt/tinyasr/libtinyasr.so"
    tinyasr_model_path: str = "/opt/tinyasr/models/en-ru-uk.tzf"
    tinyasr_vad_path: str = "/opt/tinyasr/models/silero_vad.onnx"
    tinyasr_threads: int = 2
    tinyasr_beam: int = 4

    gigaam_model_path: str = "/opt/models/GigaAM-Dev-Q8_0.gguf"
    gigaam_threads: int = 2

    initial_prompt: str = (
        "Docker, FastAPI, Python, Tailscale, Git, GitHub, Telegram, PySide6, Deepgram, SQLite, Linux, Windows, "
        "Kubernetes, Nginx, PostgreSQL, Redis, docker-compose.yml, merge conflict, healthcheck, Gemini"
    )

    llm_base_url: str = "https://api.groq.com/openai/v1"
    llm_api_key: str = ""
    llm_model: str = "llama-3.3-70b-versatile"
    llm_timeout_sec: float = 10.0
