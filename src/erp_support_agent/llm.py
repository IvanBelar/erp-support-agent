"""Capa de proveedores de chat (LLM), intercambiable y con fallback.

Igual que en embeddings, el resto del sistema solo conoce el Protocol `ChatProvider`.
A diferencia de embeddings, AQUÍ el fallback sí tiene sentido: dos LLMs distintos
pueden responder la misma pregunta con el mismo contexto. Si el principal falla
(503 por saturación, timeout, 429 por cuota), se prueba el siguiente.

Dos formas de uso:
- `generar()`: una pregunta → una respuesta de texto (RAG chat, etapa 4).
- `generar_turno()`: un paso del bucle del agente; el modelo puede pedir tools (etapa 5).
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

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


# --- Tipos para tool calling (neutrales: no dependen de Gemini) ---------------------

@dataclass(frozen=True)
class ToolSpec:
    """Lo que el LLM ve de una herramienta: nombre, cuándo usarla y qué argumentos lleva."""

    nombre: str
    descripcion: str
    schema: dict


@dataclass(frozen=True)
class LlamadaTool:
    """El LLM PIDE ejecutar esto. Todavía no se ejecutó nada."""

    nombre: str
    args: dict
    id: str | None = None


@dataclass(frozen=True)
class TurnoLLM:
    """Una respuesta del modelo dentro del bucle: texto final y/o pedidos de tools."""

    texto: str
    llamadas: list[LlamadaTool]
    modelo: str
    tokens_entrada: int
    tokens_salida: int
    # Respuesta original del proveedor, para reenviarla tal cual en la vuelta siguiente
    # (Gemini 3 exige devolver sus "thought signatures").
    crudo: Any = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class ResultadoTool:
    llamada: LlamadaTool
    resultado: dict


# Historial del agente: mensajes del usuario, turnos del modelo y resultados de tools
ItemHistorial = Mensaje | TurnoLLM | list[ResultadoTool]


class ChatProvider(Protocol):
    modelo: str

    async def generar(
        self, system: str, mensajes: Sequence[Mensaje], max_tokens: int = 1024
    ) -> RespuestaLLM: ...

    async def generar_turno(
        self,
        system: str,
        historial: Sequence[ItemHistorial],
        tools: Sequence[ToolSpec],
        max_tokens: int = 2048,
    ) -> TurnoLLM: ...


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

    async def _llamar(
        self, system: str, contents: list[dict], max_tokens: int, tools: Sequence[ToolSpec] = ()
    ) -> dict:
        body: dict[str, Any] = {
            # El system prompt va separado de la conversación (instrucciones de "fábrica")
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": contents,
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
        }
        if tools:
            body["tools"] = [{
                "functionDeclarations": [
                    # parametersJsonSchema acepta JSON Schema estándar (el que genera Pydantic)
                    {"name": t.nombre, "description": t.descripcion, "parametersJsonSchema": t.schema}
                    for t in tools
                ]
            }]
        return await post_con_reintentos(
            self._client,
            f"{self.URL}/models/{self.modelo}:generateContent",
            headers={"x-goog-api-key": self._api_key},
            json=body,
            intentos=self._intentos,
            error=LLMError,
        )

    @staticmethod
    def _texto(partes: list[dict]) -> str:
        # Las partes con thought=True son el "razonamiento interno": no se muestran
        return "".join(p.get("text", "") for p in partes if not p.get("thought")).strip()

    @staticmethod
    def _tokens(data: dict) -> tuple[int, int]:
        uso = data.get("usageMetadata", {})
        return (
            uso.get("promptTokenCount", 0),
            uso.get("candidatesTokenCount", 0) + uso.get("thoughtsTokenCount", 0),
        )

    async def generar(
        self, system: str, mensajes: Sequence[Mensaje], max_tokens: int = 1024
    ) -> RespuestaLLM:
        contents = [
            # Gemini llama "model" a lo que otros llaman "assistant"
            {"role": "model" if m.rol == "assistant" else "user", "parts": [{"text": m.texto}]}
            for m in mensajes
        ]
        data = await self._llamar(system, contents, max_tokens)
        candidato = (data.get("candidates") or [{}])[0]
        texto = self._texto(candidato.get("content", {}).get("parts", []))
        if not texto:
            # Ej.: finishReason=SAFETY o MAX_TOKENS sin texto. Que lo maneje el fallback.
            raise LLMError(f"respuesta vacía (finishReason={candidato.get('finishReason')})")
        entrada, salida = self._tokens(data)
        return RespuestaLLM(texto, self.modelo, entrada, salida)

    async def generar_turno(
        self,
        system: str,
        historial: Sequence[ItemHistorial],
        tools: Sequence[ToolSpec],
        max_tokens: int = 2048,
    ) -> TurnoLLM:
        data = await self._llamar(system, self._a_contents(historial), max_tokens, tools)
        candidato = (data.get("candidates") or [{}])[0]
        contenido = candidato.get("content") or {"role": "model", "parts": []}
        partes = contenido.get("parts", [])
        llamadas = [
            LlamadaTool(
                nombre=p["functionCall"]["name"],
                args=p["functionCall"].get("args", {}),
                id=p["functionCall"].get("id"),
            )
            for p in partes
            if "functionCall" in p
        ]
        texto = self._texto(partes)
        if not texto and not llamadas:
            raise LLMError(f"respuesta vacía (finishReason={candidato.get('finishReason')})")
        entrada, salida = self._tokens(data)
        return TurnoLLM(texto, llamadas, self.modelo, entrada, salida, crudo=contenido)

    @staticmethod
    def _a_contents(historial: Sequence[ItemHistorial]) -> list[dict]:
        """Traduce el historial neutral al formato de Gemini."""
        contents: list[dict] = []
        for item in historial:
            if isinstance(item, Mensaje):
                rol = "model" if item.rol == "assistant" else "user"
                contents.append({"role": rol, "parts": [{"text": item.texto}]})
            elif isinstance(item, TurnoLLM):
                # Reenviar la respuesta original (con thought signatures) si es de Gemini
                if isinstance(item.crudo, dict) and item.crudo.get("parts"):
                    contents.append(item.crudo)
                else:
                    contents.append({"role": "model", "parts": [{"text": item.texto or "..."}]})
            else:  # lista de resultados de tools
                contents.append({
                    "role": "user",
                    "parts": [
                        {"functionResponse": {
                            "name": r.llamada.nombre,
                            **({"id": r.llamada.id} if r.llamada.id else {}),
                            "response": r.resultado,
                        }}
                        for r in item
                    ],
                })
        return contents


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

    async def generar_turno(
        self,
        system: str,
        historial: Sequence[ItemHistorial],
        tools: Sequence[ToolSpec],
        max_tokens: int = 2048,
    ) -> TurnoLLM:
        self.errores = []
        for proveedor in self._proveedores:
            try:
                return await proveedor.generar_turno(system, historial, tools, max_tokens)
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
