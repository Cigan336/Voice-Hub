import httpx
import pytest

from app.postprocess.deterministic import apply_deterministic_cleanup
from app.postprocess.llm import LLMPostProcessor


def test_dictionary_and_snippets_word_boundaries():
    text = "я использую докер и фастапи на хоумсервер , а ещё мой сервер работает"
    dictionary = {
        "докер": "Docker",
        "фастапи": "FastAPI",
        "хоумсервер": "my-server",
    }
    snippets = {
        "мой сервер": "10.0.0.1",
    }
    out = apply_deterministic_cleanup(text, dictionary=dictionary, snippets=snippets)
    assert out == "я использую Docker и FastAPI на my-server, а ещё 10.0.0.1 работает"


def test_dictionary_does_not_corrupt_substrings():
    text = "докерный и докер"
    out = apply_deterministic_cleanup(text, dictionary={"докер": "Docker"})
    assert out == "докерный и Docker"


def test_typography_removes_double_spaces_and_space_before_punctuation():
    text = "Привет  ,  как дела   ?   Всё хорошо  !"
    out = apply_deterministic_cleanup(text)
    assert out == "Привет, как дела? Всё хорошо!"


@pytest.mark.asyncio
async def test_llm_not_called_for_raw_or_missing_key():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    proc_with_key = LLMPostProcessor(
        base_url="https://llm.test/v1",
        api_key="test-key",
        model="test-model",
        http_client=client,
    )
    res_raw = await proc_with_key.process("ну привет как бы", profile="raw")
    assert res_raw.text == "ну привет как бы"
    assert res_raw.llm_fallback is False
    assert called is False

    proc_no_key = LLMPostProcessor(
        base_url="https://llm.test/v1",
        api_key="",
        model="test-model",
        http_client=client,
    )
    res_no_key = await proc_no_key.process("ну привет", profile="chat")
    assert res_no_key.text == "ну привет"
    assert res_no_key.llm_fallback is True
    assert called is False
    await client.aclose()


@pytest.mark.asyncio
async def test_llm_chat_and_clean_profiles():
    seen_payloads = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        seen_payloads.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Привет, запусти Docker!"}}]},
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    proc = LLMPostProcessor(
        base_url="https://llm.test/v1",
        api_key="test-key",
        model="llama-test",
        http_client=client,
    )
    res = await proc.process("ну привет типа запусти Docker", profile="chat")
    assert res.text == "Привет, запусти Docker!"
    assert res.llm_fallback is False
    assert len(seen_payloads) == 1
    assert seen_payloads[0]["model"] == "llama-test"
    await client.aclose()


@pytest.mark.asyncio
async def test_llm_fail_open_on_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "unavailable"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    proc = LLMPostProcessor(
        base_url="https://llm.test/v1",
        api_key="test-key",
        model="llama-test",
        http_client=client,
    )
    res = await proc.process("исходный текст", profile="clean")
    assert res.text == "исходный текст"
    assert res.llm_fallback is True
    await client.aclose()
