"""Capa de proveedores de chat (LLM), intercambiable y con fallback.

Igual que en embeddings, el resto del sistema solo conoce el Protocol `ChatProvider`.
A diferencia de embeddings, AQUÍ el fallback sí tiene sentido: dos LLMs distintos
pueden responder la misma pregunta con el mismo contexto. Si el principal falla
(503 por saturación, timeout, 429 por cuota), se prueba el siguiente.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

import httpx

from erp_support_agent.config import Settings
from erp_support_agent.proveedores import ProveedorError, post_con_reintentos


class LLMError(ProveedorError):
    """Falla de un proveedor de chat."""


@dataclass(frozen=True)
class Mensaje:
    rol: Literal["user", "assistant"]
    texto: str


@dataclass(frozen=True)
class RespuestaLLM:
    texto: str
    modelo: str  # el que respondió de verdad (puede ser el fallback)
    tokens_entrada: int
    tokens_salida: int  # incluye tokens de "pensamiento" si el modelo los usa


class ChatProvider(Protocol):
    modelo: str

    async def generar(
        self, system: str, mensajes: Sequence[Mensaje], max_tokens: int = 1024
    ) -> RespuestaLLM: ...


class GeminiChat:
    URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        api_key: str,
        modelo: str,
        temperatura: float = 0.2,
        timeout_s: float = 30,
        thinking_level: str | None = None,
        intentos: int = 2,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.modelo = modelo
        self._api_key = api_key
        self._temperatura = temperatura
        self._thinking_level = thinking_level
        # Pocos reintentos: en un chat la latencia importa; si falla, mejor pasar al fallback.
        self._intentos = intentos
        self._client = client or httpx.AsyncClient(timeout=timeout_s)

    async def generar(
        self, system: str, mensajes: Sequence[Mensaje], max_tokens: int = 1024
    ) -> RespuestaLLM:
        data = await post_con_reintentos(
            self._client,
            f"{self.URL}/models/{self.modelo}:generateContent",
            headers={"x-goog-api-key": self._api_key},
            json={
                # El system prompt va separado de la conversación (instrucciones de "fábrica")
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [
                    # Gemini llama "model" a lo que otros llaman "assistant"
                    {"role": "model" if m.rol == "assistant" else "user", "parts": [{"text": m.texto}]}
                    for m in mensajes
                ],
                "generationConfig": {
                    # Temperatura baja = respuestas más estables y apegadas al contexto
                    "temperature": self._temperatura,
                    # Ojo: en modelos con razonamiento, los tokens de pensamiento
                    # también consumen este máximo.
                    "maxOutputTokens": max_tokens,
                    **(
                        {"thinkingConfig": {"thinkingLevel": self._thinking_level}}
                        if self._thinking_level
                        else {}
                    ),
                },
            },
            intentos=self._intentos,
            error=LLMError,
        )
        candidato = (data.get("candidates") or [{}])[0]
        partes = candidato.get("content", {}).get("parts", [])
        # Las partes con thought=True son el "razonamiento interno": no se muestran
        texto = "".join(p.get("text", "") for p in partes if not p.get("thought")).strip()
        if not texto:
            # Ej.: finishReason=SAFETY o MAX_TOKENS sin texto. Que lo maneje el fallback.
            raise LLMError(f"respuesta vacía (finishReason={candidato.get('finishReason')})")

        uso = data.get("usageMetadata", {})
        return RespuestaLLM(
            texto=texto,
            modelo=self.modelo,
            tokens_entrada=uso.get("promptTokenCount", 0),
            tokens_salida=uso.get("candidatesTokenCount", 0) + uso.get("thoughtsTokenCount", 0),
        )


class ChatConFallback:
    """Prueba cada proveedor en orden hasta que uno responda (patrón 'chain of responsibility')."""

    def __init__(self, proveedores: Sequence[ChatProvider]) -> None:
        if not proveedores:
            raise ValueError("se necesita al menos un proveedor")
        self._proveedores = list(proveedores)
        self.modelo = " → ".join(p.modelo for p in self._proveedores)
        self.errores: list[str] = []  # último intento fallido por proveedor (para logs/métricas)

    async def generar(
        self, system: str, mensajes: Sequence[Mensaje], max_tokens: int = 1024
    ) -> RespuestaLLM:
        self.errores = []
        for proveedor in self._proveedores:
            try:
                return await proveedor.generar(system, mensajes, max_tokens)
            except ProveedorError as exc:
                self.errores.append(f"{proveedor.modelo}: {exc}")
        raise LLMError("todos los proveedores fallaron: " + " | ".join(self.errores))


def crear_chat(settings: Settings) -> ChatProvider:
    """Factory: principal + fallback opcional, según la configuración."""
    if not settings.gemini_api_key:
        raise LLMError("falta GEMINI_API_KEY en .env")
    key = settings.gemini_api_key.get_secret_value()
    modelos = [settings.llm_model]
    if settings.llm_fallback_model:
        modelos.append(settings.llm_fallback_model)
    proveedores = [
        GeminiChat(
            key, m, timeout_s=settings.llm_timeout_s, thinking_level=settings.llm_thinking_level
        )
        for m in modelos
    ]
    return proveedores[0] if len(proveedores) == 1 else ChatConFallback(proveedores)
