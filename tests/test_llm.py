"""Tests de la capa de chat: sin red, sin costo (MockTransport + proveedores falsos)."""

import json

import httpx
import pytest

from erp_support_agent.config import Settings
from erp_support_agent.llm import (
    ChatConFallback,
    GeminiChat,
    LLMError,
    Mensaje,
    RespuestaLLM,
    crear_chat,
)

pytestmark = pytest.mark.anyio


def gemini_ok(texto: str = "Hola") -> dict:
    return {
        "candidates": [{"content": {"parts": [
            {"text": "pensando...", "thought": True},  # razonamiento interno: se descarta
            {"text": texto},
        ]}, "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 5, "thoughtsTokenCount": 20},
    }


async def test_gemini_arma_request_y_parsea_respuesta() -> None:
    capturado: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        capturado.append(json.loads(request.content))
        return httpx.Response(200, json=gemini_ok("Respuesta final"))

    chat = GeminiChat("k", "modelo-x", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    r = await chat.generar("Eres soporte.", [Mensaje("user", "hola"), Mensaje("assistant", "¿sí?")])

    body = capturado[0]
    assert body["systemInstruction"]["parts"][0]["text"] == "Eres soporte."
    assert [c["role"] for c in body["contents"]] == ["user", "model"]  # assistant → model
    assert r == RespuestaLLM("Respuesta final", "modelo-x", tokens_entrada=50, tokens_salida=25)


async def test_gemini_respuesta_vacia_es_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": [{"finishReason": "SAFETY"}]})

    chat = GeminiChat("k", "m", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    with pytest.raises(LLMError, match="SAFETY"):
        await chat.generar("s", [Mensaje("user", "x")])


class ChatFalso:
    def __init__(self, modelo: str, falla: bool = False) -> None:
        self.modelo, self.falla, self.llamadas = modelo, falla, 0

    async def generar(self, system, mensajes, max_tokens=1024) -> RespuestaLLM:
        self.llamadas += 1
        if self.falla:
            raise LLMError("HTTP 503: high demand")
        return RespuestaLLM("ok", self.modelo, 1, 1)


async def test_fallback_usa_el_segundo_si_el_primero_falla() -> None:
    principal, respaldo = ChatFalso("a", falla=True), ChatFalso("b")
    chat = ChatConFallback([principal, respaldo])

    r = await chat.generar("s", [Mensaje("user", "x")])

    assert r.modelo == "b"  # la respuesta dice quién respondió de verdad
    assert chat.errores == ["a: HTTP 503: high demand"]


async def test_fallback_no_llama_al_segundo_si_el_primero_funciona() -> None:
    principal, respaldo = ChatFalso("a"), ChatFalso("b")
    await ChatConFallback([principal, respaldo]).generar("s", [Mensaje("user", "x")])
    assert (principal.llamadas, respaldo.llamadas) == (1, 0)


async def test_fallback_falla_si_todos_fallan() -> None:
    chat = ChatConFallback([ChatFalso("a", falla=True), ChatFalso("b", falla=True)])
    with pytest.raises(LLMError, match="todos los proveedores fallaron"):
        await chat.generar("s", [Mensaje("user", "x")])


def test_factory_arma_principal_y_fallback_desde_config() -> None:
    chat = crear_chat(Settings(_env_file=None, gemini_api_key="k"))
    assert chat.modelo == "gemini-3.5-flash → gemini-3.5-flash-lite"

    sin_fallback = crear_chat(Settings(_env_file=None, gemini_api_key="k", llm_fallback_model=None))
    assert isinstance(sin_fallback, GeminiChat)


async def test_gemini_envia_thinking_level_solo_si_esta_configurado() -> None:
    cuerpos: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        cuerpos.append(json.loads(request.content))
        return httpx.Response(200, json=gemini_ok())

    transporte = httpx.MockTransport(handler)
    await GeminiChat("k", "m", thinking_level="low", client=httpx.AsyncClient(transport=transporte)).generar("s", [Mensaje("user", "x")])
    await GeminiChat("k", "m", client=httpx.AsyncClient(transport=transporte)).generar("s", [Mensaje("user", "x")])

    assert cuerpos[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert "thinkingConfig" not in cuerpos[1]["generationConfig"]
