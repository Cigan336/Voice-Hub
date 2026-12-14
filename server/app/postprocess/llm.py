from dataclasses import dataclass
import httpx


PROFILE_PROMPTS = {
    "chat": (
        "Ты редактор голосовой диктовки для мессенджеров и рабочих чатов. "
        "Убери слова-паразиты (ну, типа, короче, эээ, как бы), повторы и оговорки при самоисправлении, "
        "расставь пунктуацию, но сохрани живой разговорный тон и все английские IT-термины в исходном виде. "
        "Верни ТОЛЬКО исправленный текст без пояснений."
    ),
    "clean": (
        "Ты редактор текста. Преврати расшифровку речи в грамотный, чёткий и аккуратный текст "
        "без слов-паразитов и оговорок, сохранив смысл и все технические термины. "
        "Верни ТОЛЬКО готовый текст без комментариев."
    ),
}


@dataclass
class LLMResult:
    text: str
    llm_fallback: bool = False


class LLMPostProcessor:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout_sec: float = 10.0,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = api_key or ""
        self.model = model or ""
        self.timeout_sec = timeout_sec
        self._http_client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self.base_url and self.api_key and self.model)

    async def process(self, text: str, profile: str = "raw") -> LLMResult:
        if not text or profile == "raw" or profile not in PROFILE_PROMPTS:
            return LLMResult(text=text, llm_fallback=False)

        if not self.is_configured:
            return LLMResult(text=text, llm_fallback=True)

        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": PROFILE_PROMPTS[profile]},
                {"role": "user", "content": text},
            ],
        }

        try:
            if self._http_client is not None:
                resp = await self._http_client.post(
                    url, headers=headers, json=payload, timeout=self.timeout_sec
                )
            else:
                async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
                    resp = await client.post(url, headers=headers, json=payload)

            resp.raise_for_status()
            data = resp.json()
            content = (
                data.get("choices", [{}])[0]
                .get("message", {})
                .get("content", "")
                .strip()
            )
            if not content:
                return LLMResult(text=text, llm_fallback=True)
            return LLMResult(text=content, llm_fallback=False)
        except Exception:
            return LLMResult(text=text, llm_fallback=True)
