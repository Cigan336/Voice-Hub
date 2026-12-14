import json
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect, status

from app.auth import verify_http_token, verify_ws_token
from app.config import Settings
from app.postprocess.deterministic import apply_deterministic_cleanup
from app.postprocess.llm import LLMPostProcessor
from app.postprocess.phonetic import parse_glossary
from app.streaming import GroqSegmentStreamer
from app.stt.base import STTProvider
from app.stt.deepgram_provider import DeepgramRealtimeStreamer, DeepgramSTTProvider
from app.stt.gigaam_provider import GigaAMRealtimeStreamer, GigaAMSTTProvider
from app.stt.groq_provider import GroqSTTProvider
from app.stt.tinyasr_provider import TinyASRSTTProvider, TinyASRRealtimeStreamer


def _parse_json_dict(raw: str | None) -> dict[str, str]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {str(k): str(v) for k, v in parsed.items()}
    except json.JSONDecodeError:
        pass
    return {}


def create_app(
    settings: Settings | None = None,
    deepgram_provider: STTProvider | None = None,
    groq_provider: STTProvider | None = None,
    llm_processor: LLMPostProcessor | None = None,
    deepgram_streamer_factory=None,
    tinyasr_provider: STTProvider | None = None,
    tinyasr_streamer_factory=None,
    gigaam_provider: STTProvider | None = None,
    gigaam_streamer_factory=None,
) -> FastAPI:
    cfg = settings or Settings()
    dg_stt = deepgram_provider or DeepgramSTTProvider(
        api_key=cfg.deepgram_api_key,
        model=cfg.deepgram_model,
        default_language=cfg.deepgram_language,
        timeout_sec=cfg.deepgram_timeout_sec,
    )
    groq_stt = groq_provider or GroqSTTProvider(
        api_key=cfg.groq_api_key,
        model=cfg.groq_stt_model,
        base_url=cfg.groq_base_url,
        timeout_sec=cfg.groq_timeout_sec,
    )
    tinyasr_stt = tinyasr_provider or TinyASRSTTProvider(
        lib_path=cfg.tinyasr_lib_path,
        model_path=cfg.tinyasr_model_path,
        vad_path=cfg.tinyasr_vad_path,
        threads=cfg.tinyasr_threads,
        beam=cfg.tinyasr_beam,
    )
    gigaam_stt = gigaam_provider or GigaAMSTTProvider(
        model_path=cfg.gigaam_model_path,
        threads=cfg.gigaam_threads,
    )
    llm = llm_processor or LLMPostProcessor(
        base_url=cfg.llm_base_url,
        api_key=cfg.llm_api_key,
        model=cfg.llm_model,
        timeout_sec=cfg.llm_timeout_sec,
    )

    app = FastAPI(title="Voice Hub Cloud STT & LLM API", version="0.5.0")
    app.state.settings = cfg
    app.state.deepgram_stt = dg_stt
    app.state.groq_stt = groq_stt
    app.state.tinyasr_stt = tinyasr_stt
    app.state.gigaam_stt = gigaam_stt
    app.state.llm = llm

    def _select_provider(name: str) -> STTProvider:
        if name == "groq":
            return app.state.groq_stt
        if name == "tinyasr":
            return app.state.tinyasr_stt
        if name == "gigaam":
            return app.state.gigaam_stt
        return app.state.deepgram_stt

    @app.get("/health")
    async def health(request: Request):
        s: Settings = request.app.state.settings
        return {
            "status": "ok",
            "model": s.deepgram_model,
            "deepgram_configured": bool(s.deepgram_api_key),
            "groq_configured": bool(s.groq_api_key),
            "tinyasr_configured": bool(getattr(app.state.tinyasr_stt, "is_configured", False)),
            "gigaam_configured": bool(getattr(app.state.gigaam_stt, "is_configured", False)),
            "llm_configured": app.state.llm.is_configured,
        }

    @app.get("/v1/models", dependencies=[Depends(verify_http_token)])
    async def list_models(request: Request):
        s: Settings = request.app.state.settings
        providers = {
            "deepgram": {
                "model": s.deepgram_model,
                "language": s.deepgram_language,
                "configured": bool(s.deepgram_api_key),
            },
            "groq": {
                "model": s.groq_stt_model,
                "configured": bool(s.groq_api_key),
            },
        }
        if getattr(app.state.tinyasr_stt, "is_configured", False):
            providers["tinyasr"] = {
                "model": "en-ru-uk",
                "languages": getattr(app.state.tinyasr_stt, "supported_langs", ["en", "ru", "uk"]),
                "configured": True,
            }
        if getattr(app.state.gigaam_stt, "is_configured", False):
            providers["gigaam"] = {
                "model": "GigaAM-Dev-Q8_0",
                "languages": ["ru", "en"],
                "configured": True,
            }
        return {
            "providers": providers,
            "profiles": ["raw", "chat", "clean"],
            "default_language": s.deepgram_language,
        }

    @app.post("/v1/transcribe", dependencies=[Depends(verify_http_token)])
    async def transcribe(
        request: Request,
        file: UploadFile = File(...),
        provider: str = Form("deepgram"),
        profile: str = Form("raw"),
        language: str | None = Form(None),
        prompt: str | None = Form(None),
        dictionary: str | None = Form(None),
        snippets: str | None = Form(None),
    ):
        audio_bytes = await file.read()
        if not audio_bytes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Audio file is empty",
            )

        s: Settings = request.app.state.settings
        stt = _select_provider(provider)
        dict_map = _parse_json_dict(dictionary)
        snippet_map = _parse_json_dict(snippets)
        effective_prompt = prompt if prompt is not None else s.initial_prompt

        try:
            stt_res = await stt.transcribe_bytes(
                audio_bytes=audio_bytes,
                filename=file.filename or "audio.wav",
                language=language or s.deepgram_language,
                prompt=effective_prompt,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        glossary = (
            parse_glossary(effective_prompt, dict_map)
            if provider != "gigaam" and (effective_prompt or dict_map)
            else None
        )
        cleaned = apply_deterministic_cleanup(
            stt_res.text,
            dictionary=dict_map,
            snippets=snippet_map,
            glossary=glossary,
        )
        llm_res = await app.state.llm.process(cleaned, profile=profile)
        return {
            "text": llm_res.text,
            "raw_text": stt_res.text,
            "language": stt_res.language,
            "provider": provider,
            "profile": profile,
            "llm_fallback": llm_res.llm_fallback,
        }

    @app.websocket("/v1/stream")
    async def stream_ws(websocket: WebSocket):
        if not verify_ws_token(websocket):
            await websocket.close(code=1008, reason="Unauthorized")
            return

        await websocket.accept()
        s: Settings = websocket.app.state.settings
        streamer = None

        async def _emit_ws(event: dict) -> None:
            await websocket.send_json(event)

        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break

                if message.get("text") is not None:
                    try:
                        payload = json.loads(message["text"])
                    except json.JSONDecodeError:
                        await _emit_ws({"type": "error", "message": "Invalid JSON control message"})
                        continue

                    msg_type = payload.get("type")
                    if msg_type == "start":
                        provider_name = str(payload.get("provider", "deepgram"))
                        profile = str(payload.get("profile", "raw"))
                        language = payload.get("language") or s.deepgram_language
                        prompt = payload.get("prompt") if payload.get("prompt") is not None else s.initial_prompt
                        dict_map = payload.get("dictionary") if isinstance(payload.get("dictionary"), dict) else {}
                        snippet_map = payload.get("snippets") if isinstance(payload.get("snippets"), dict) else {}

                        clean_dict = {str(k): str(v) for k, v in dict_map.items()}
                        clean_snippets = {str(k): str(v) for k, v in snippet_map.items()}

                        if provider_name == "groq":
                            streamer = GroqSegmentStreamer(
                                stt_provider=app.state.groq_stt,
                                llm_processor=app.state.llm,
                                profile=profile,
                                language=language,
                                prompt=prompt,
                                dictionary=clean_dict,
                                snippets=clean_snippets,
                                emit=_emit_ws,
                            )
                        elif provider_name == "gigaam":
                            if gigaam_streamer_factory is not None:
                                streamer = gigaam_streamer_factory(
                                    profile=profile,
                                    language=language,
                                    dictionary=clean_dict,
                                    snippets=clean_snippets,
                                    emit=_emit_ws,
                                )
                            else:
                                if not isinstance(app.state.gigaam_stt, GigaAMSTTProvider):
                                    raise RuntimeError("gigaam provider required")
                                streamer = GigaAMRealtimeStreamer(
                                    provider=app.state.gigaam_stt,
                                    llm_processor=app.state.llm,
                                    profile=profile,
                                    language=language,
                                    prompt=prompt,
                                    dictionary=clean_dict,
                                    snippets=clean_snippets,
                                    emit=_emit_ws,
                                )
                            await streamer.start()
                        elif provider_name == "tinyasr":
                            if tinyasr_streamer_factory is not None:
                                streamer = tinyasr_streamer_factory(
                                    profile=profile,
                                    language=language,
                                    dictionary=clean_dict,
                                    snippets=clean_snippets,
                                    emit=_emit_ws,
                                )
                            else:
                                if not isinstance(app.state.tinyasr_stt, TinyASRSTTProvider):
                                    raise RuntimeError("tinyasr provider required")
                                streamer = TinyASRRealtimeStreamer(
                                    provider=app.state.tinyasr_stt,
                                    llm_processor=app.state.llm,
                                    profile=profile,
                                    language=language,
                                    prompt=prompt,
                                    dictionary=clean_dict,
                                    snippets=clean_snippets,
                                    emit=_emit_ws,
                                )
                            await streamer.start()
                        else:
                            if deepgram_streamer_factory is not None:
                                streamer = deepgram_streamer_factory(
                                    profile=profile,
                                    language=language,
                                    dictionary=clean_dict,
                                    snippets=clean_snippets,
                                    emit=_emit_ws,
                                )
                            else:
                                if not isinstance(app.state.deepgram_stt, DeepgramSTTProvider):
                                    raise RuntimeError("Deepgram realtime provider required")
                                streamer = DeepgramRealtimeStreamer(
                                    provider=app.state.deepgram_stt,
                                    llm_processor=app.state.llm,
                                    profile=profile,
                                    language=language,
                                    prompt=prompt,
                                    dictionary=clean_dict,
                                    snippets=clean_snippets,
                                    emit=_emit_ws,
                                )
                            await streamer.start()

                    elif msg_type == "stop":
                        if streamer is not None:
                            await streamer.finalize()
                        else:
                            await _emit_ws({"type": "done", "text": ""})
                        break
                    elif msg_type == "cancel":
                        if streamer is not None:
                            await streamer.cancel()
                        break

                elif message.get("bytes") is not None and streamer is not None:
                    await streamer.feed_pcm(message["bytes"])

        except WebSocketDisconnect:
            if streamer is not None:
                await streamer.cancel()
        except Exception as exc:
            try:
                await _emit_ws({"type": "error", "message": str(exc)})
            except Exception:
                pass
            if streamer is not None:
                await streamer.cancel()

    return app


app = create_app()
