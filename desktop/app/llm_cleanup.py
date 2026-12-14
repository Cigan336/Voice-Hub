import httpx

from app.config import AppConfig


_LLM_PROMPTS = {
    "chat": (
        "Ты редактор голосовой диктовки на русском языке с английскими IT-терминами. "
        "Исправь фонетические искажения IT-названий и команд по контексту "
        "(например: Cloud -> Claude, Cubernetes -> Kubernetes, PostGrew SQL -> PostgreSQL, "
        "ngings -> Nginx, GitPool -> git pull, redice -> Redis, пара Kit -> Parakeet, error точка log -> error.log), "
        "убери явные оговорки/повторы (например, «во-первых, повтор») и расставь пунктуацию. "
        "НИКОГДА не цензурируй, не удаляй, не маскируй и не смягчай мат и ненормативную лексику — сохраняй все слова автора дословно. "
        "НЕ перефразируй предложения и не используй Markdown-разметку или бэктики (`). "
        "Верни ТОЛЬКО готовый текст без пояснений и кавычек."
    ),
    "clean": (
        "Ты редактор текста. Исправь искажённые английские IT-термины и расставь пунктуацию и абзацы. "
        "НИКОГДА не цензурируй, не удаляй и не смягчай мат и разговорную лексику — сохраняй слова автора дословно. "
        "Не используй Markdown-разметку и бэктики (`). Верни ТОЛЬКО итоговый текст без комментариев."
    ),
}


class ClientLLMCleaner:
    def __init__(self, timeout_sec: float = 8.0) -> None:
        self.timeout_sec = timeout_sec

    def cleanup(self, text: str, profile: str, config: AppConfig) -> str:
        if not text or profile not in _LLM_PROMPTS:
            return text
        api_key = (config.llm_api_key or "").strip()
        base_url = (config.llm_base_url or "").strip().rstrip("/")
        model = (config.llm_model or "").strip()
        if not api_key or not base_url or not model:
            return text

        try:
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.0,
                    "messages": [
                        {"role": "system", "content": _LLM_PROMPTS[profile]},
                        {"role": "user", "content": text},
                    ],
                },
                timeout=self.timeout_sec,
                trust_env=True,
            )
            resp.raise_for_status()
            data = resp.json()
            cleaned = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            return cleaned or text
        except Exception:
            return text
