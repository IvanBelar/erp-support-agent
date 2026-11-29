"""Tests de la capa de embeddings e ingesta, SIN red y SIN gastar dinero.

httpx.MockTransport intercepta los requests: es como `nock` o `msw` en Node.
"""

import json
from datetime import date

import httpx
import pytest

from erp_support_agent.config import Settings
from erp_support_agent.rag.chunking import Chunk
from erp_support_agent.rag.embeddings import (
    EmbeddingError,
    GeminiEmbeddings,
    OpenAIEmbeddings,
    crear_proveedor,
    normalizar_l2,
)
from erp_support_agent.rag.ingesta import planificar, vector_a_sql

# Los tests `async def` de este archivo corren con el plugin anyio (ver conftest.py)
pytestmark = pytest.mark.anyio


def cliente_falso(handler) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def respuesta_gemini(request: httpx.Request) -> httpx.Response:
    n = len(json.loads(request.content)["requests"])
    return httpx.Response(200, json={"embeddings": [{"values": [3.0, 4.0]} for _ in range(n)]})


# --- Gemini --------------------------------------------------------------------

async def test_gemini_arma_bien_el_request() -> None:
    capturado: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        capturado.append(request)
        return respuesta_gemini(request)

    prov = GeminiEmbeddings("clave-falsa", dimensiones=768, client=cliente_falso(handler))
    vectores = await prov.embed(["hola", "chau"], "consulta")

    req = capturado[0]
    body = json.loads(req.content)
    assert req.headers["x-goog-api-key"] == "clave-falsa"
    assert "clave-falsa" not in str(req.url)  # la clave nunca va en la URL
    assert body["requests"][0]["taskType"] == "RETRIEVAL_QUERY"
    assert body["requests"][0]["outputDimensionality"] == 768
    assert vectores == [[0.6, 0.8], [0.6, 0.8]]  # [3,4] normalizado a largo 1


async def test_gemini_parte_en_lotes_de_100() -> None:
    llamadas: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        llamadas.append(len(json.loads(request.content)["requests"]))
        return respuesta_gemini(request)

    prov = GeminiEmbeddings("k", client=cliente_falso(handler))
    vectores = await prov.embed([f"t{i}" for i in range(250)], "documento")

    assert llamadas == [100, 100, 50]
    assert len(vectores) == 250


async def test_reintenta_ante_429_y_luego_funciona(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("asyncio.sleep", _sin_espera)  # no esperar de verdad en el test
    respuestas = iter([httpx.Response(429, json={}), httpx.Response(503, json={})])

    def handler(request: httpx.Request) -> httpx.Response:
        return next(respuestas, None) or respuesta_gemini(request)

    prov = GeminiEmbeddings("k", client=cliente_falso(handler))
    assert len(await prov.embed(["x"], "documento")) == 1


async def test_error_no_reintentable_falla_rapido() -> None:
    intentos = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal intentos
        intentos += 1
        return httpx.Response(402, json={"error": "sin saldo"})

    prov = GeminiEmbeddings("clave-secreta", client=cliente_falso(handler))
    with pytest.raises(EmbeddingError, match="402") as exc:
        await prov.embed(["x"], "documento")

    assert intentos == 1  # 402 no se arregla reintentando
    assert "clave-secreta" not in str(exc.value)


async def _sin_espera(_: float) -> None:
    return None


# --- OpenAI y factory -----------------------------------------------------------

async def test_openai_arma_bien_el_request_y_respeta_el_orden() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer k"
        assert body["dimensions"] == 768
        # OpenAI devuelve un `index` por item: lo devolvemos desordenado a propósito
        return httpx.Response(200, json={"data": [
            {"index": 1, "embedding": [0.0, 2.0]},
            {"index": 0, "embedding": [2.0, 0.0]},
        ]})

    prov = OpenAIEmbeddings("k", client=cliente_falso(handler))
    assert await prov.embed(["a", "b"], "documento") == [[1.0, 0.0], [0.0, 1.0]]


def test_factory_elige_proveedor_segun_config() -> None:
    gem = crear_proveedor(Settings(_env_file=None, gemini_api_key="g"))
    oai = crear_proveedor(Settings(_env_file=None, embedding_provider="openai", openai_api_key="o"))

    assert isinstance(gem, GeminiEmbeddings) and gem.modelo == "gemini-embedding-001"
    assert isinstance(oai, OpenAIEmbeddings) and oai.modelo == "text-embedding-3-small"


def test_factory_sin_clave_da_error_claro() -> None:
    with pytest.raises(EmbeddingError, match="GEMINI_API_KEY"):
        crear_proveedor(Settings(_env_file=None))


# --- Ingesta (lógica pura) --------------------------------------------------------

def _chunk(idx: int, contenido: str = "texto") -> Chunk:
    return Chunk("doc", "Doc", "1.0", date(2026, 1, 1), "Sec", idx, contenido)


def test_planificar_solo_embebe_lo_nuevo_o_cambiado() -> None:
    sin_cambios, modificado, nuevo = _chunk(0), _chunk(1, "texto NUEVO"), _chunk(2)
    existentes = {
        ("1.0", 0): (sin_cambios.contenido_hash, "modelo-a"),
        ("1.0", 1): (_chunk(1, "texto viejo").contenido_hash, "modelo-a"),
    }

    pendientes = planificar([sin_cambios, modificado, nuevo], existentes, "modelo-a")

    assert pendientes == [modificado, nuevo]


def test_planificar_reembebe_todo_si_cambia_el_modelo() -> None:
    c = _chunk(0)
    existentes = {("1.0", 0): (c.contenido_hash, "modelo-viejo")}

    assert planificar([c], existentes, "modelo-nuevo") == [c]


def test_vector_a_sql_y_normalizacion() -> None:
    assert vector_a_sql([0.5, -1.0]) == "[0.5,-1]"
    assert normalizar_l2([0.0, 0.0]) == [0.0, 0.0]  # no divide por cero
