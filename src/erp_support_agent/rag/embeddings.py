"""Capa de proveedores de embeddings, intercambiable por configuración.

El resto del sistema solo conoce el `Protocol` EmbeddingProvider (como una
`interface` de TypeScript). Qué clase concreta se usa lo decide
`crear_proveedor()` leyendo Settings → cambiar de Gemini a OpenAI es tocar el .env.

Nota: aquí NO hay fallback automático entre proveedores. Un vector de Gemini y
uno de OpenAI viven en "mapas" distintos: buscar con uno sobre chunks del otro
da resultados basura. El fallback tiene sentido en el chat (etapa 4), no aquí.
"""

import asyncio
import math
import random
from collections.abc import Sequence
from typing import Literal, Protocol

import httpx

from erp_support_agent.config import Settings

Tarea = Literal["documento", "consulta"]

# Errores transitorios: vale la pena reintentar (límite de velocidad o falla del servidor)
_REINTENTABLES = {429, 500, 502, 503, 504}


class EmbeddingError(RuntimeError):
    """Falla del proveedor de embeddings (sin datos sensibles en el mensaje)."""


class EmbeddingProvider(Protocol):
    modelo: str
    dimensiones: int

    async def embed(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]: ...


def normalizar_l2(v: list[float]) -> list[float]:
    """Escala el vector a largo 1. Con vectores normalizados, coseno = producto punto.

    Google lo recomienda al pedir menos de 3072 dimensiones a gemini-embedding-001.
    """
    norma = math.sqrt(sum(x * x for x in v))
    return [x / norma for x in v] if norma else v


async def post_con_reintentos(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    json: dict,
    intentos: int = 4,
    espera_base: float = 1.0,
) -> dict:
    """POST con reintentos y backoff exponencial (1s, 2s, 4s... + jitter).

    Jitter = un poco de azar en la espera, para que muchos clientes que fallaron
    a la vez no reintenten todos en el mismo instante.
    """
    for intento in range(intentos):
        try:
            r = await client.post(url, headers=headers, json=json)
        except httpx.TransportError as exc:  # timeout, conexión cortada, DNS...
            if intento == intentos - 1:
                raise EmbeddingError(f"error de red: {type(exc).__name__}") from exc
        else:
            if r.status_code == 200:
                return r.json()
            if r.status_code not in _REINTENTABLES or intento == intentos - 1:
                # No incluimos headers ni body del request: ahí está la API key.
                raise EmbeddingError(f"HTTP {r.status_code}: {r.text[:300]}")
        await asyncio.sleep(espera_base * 2**intento + random.uniform(0, 0.5))
    raise AssertionError("inalcanzable")


class GeminiEmbeddings:
    URL = "https://generativelanguage.googleapis.com/v1beta"
    MAX_LOTE = 100  # máximo de textos por llamada a batchEmbedContents
    _TAREAS = {"documento": "RETRIEVAL_DOCUMENT", "consulta": "RETRIEVAL_QUERY"}

    def __init__(
        self,
        api_key: str,
        modelo: str = "gemini-embedding-001",
        dimensiones: int = 768,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.modelo = modelo
        self.dimensiones = dimensiones
        self._api_key = api_key
        # El client se puede inyectar: en tests le pasamos uno con un transporte falso.
        self._client = client or httpx.AsyncClient(timeout=30)

    async def embed(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]:
        vectores: list[list[float]] = []
        for i in range(0, len(textos), self.MAX_LOTE):
            lote = textos[i : i + self.MAX_LOTE]
            data = await post_con_reintentos(
                self._client,
                f"{self.URL}/models/{self.modelo}:batchEmbedContents",
                headers={"x-goog-api-key": self._api_key},  # en header, nunca en la URL
                json={
                    "requests": [
                        {
                            "model": f"models/{self.modelo}",
                            "content": {"parts": [{"text": t}]},
                            "taskType": self._TAREAS[tarea],
                            "outputDimensionality": self.dimensiones,
                        }
                        for t in lote
                    ]
                },
            )
            vectores.extend(normalizar_l2(e["values"]) for e in data["embeddings"])
        return vectores


class OpenAIEmbeddings:
    URL = "https://api.openai.com/v1/embeddings"
    MAX_LOTE = 100

    def __init__(
        self,
        api_key: str,
        modelo: str = "text-embedding-3-small",
        dimensiones: int = 768,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.modelo = modelo
        self.dimensiones = dimensiones
        self._api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=30)

    async def embed(self, textos: Sequence[str], tarea: Tarea) -> list[list[float]]:
        # OpenAI no distingue documento/consulta: el parámetro se ignora.
        vectores: list[list[float]] = []
        for i in range(0, len(textos), self.MAX_LOTE):
            data = await post_con_reintentos(
                self._client,
                self.URL,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self.modelo,
                    "input": list(textos[i : i + self.MAX_LOTE]),
                    "dimensions": self.dimensiones,
                },
            )
            ordenados = sorted(data["data"], key=lambda d: d["index"])
            vectores.extend(normalizar_l2(d["embedding"]) for d in ordenados)
        return vectores


def crear_proveedor(settings: Settings) -> EmbeddingProvider:
    """Factory: elige la implementación según la configuración."""
    if settings.embedding_provider == "gemini":
        if not settings.gemini_api_key:
            raise EmbeddingError("falta GEMINI_API_KEY en .env")
        return GeminiEmbeddings(
            settings.gemini_api_key.get_secret_value(),
            modelo=settings.embedding_model or "gemini-embedding-001",
            dimensiones=settings.embedding_dimensions,
        )
    if not settings.openai_api_key:
        raise EmbeddingError("falta OPENAI_API_KEY en .env")
    return OpenAIEmbeddings(
        settings.openai_api_key.get_secret_value(),
        modelo=settings.embedding_model or "text-embedding-3-small",
        dimensiones=settings.embedding_dimensions,
    )
