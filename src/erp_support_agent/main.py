"""Punto de entrada HTTP de la aplicación (FastAPI)."""

import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from erp_support_agent import __version__
from erp_support_agent.agente.bucle import SYSTEM_AGENTE, EjecutorHerramientas
from erp_support_agent.agente.confirmaciones import ResultadoConfirmacion
from erp_support_agent.agente.herramientas import ContextoHerramientas
from erp_support_agent.agente.servicio import (
    ConversacionNoEncontrada,
    RespuestaAgente,
    atender,
    confirmar,
)
from erp_support_agent.config import Settings, get_settings
from erp_support_agent.llm import ChatProvider, LLMError, crear_chat
from erp_support_agent.memoria.repositorio import Memoria, MemoriaPostgres
from erp_support_agent.observabilidad.trazas import (
    RegistroEnRAM,
    RegistroPostgres,
    RegistroTrazas,
    Traza,
    traza_de_agente,
    traza_de_chat,
    traza_de_error,
)
from erp_support_agent.rag.busqueda import Buscador, BuscadorPgvector, ResultadoBusqueda
from erp_support_agent.rag.chat import SYSTEM_PROMPT, RespuestaChat, responder
from erp_support_agent.rag.embeddings import EmbeddingError, crear_proveedor


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Recursos que viven mientras vive la app (como un onStartup/onShutdown).

    El pool de conexiones se abre UNA vez al arrancar y se comparte entre
    requests: abrir una conexión nueva a Supabase por request cuesta ~100-300 ms.
    Si no hay DATABASE_URL la app arranca igual (/health sigue funcionando).
    """
    settings = get_settings()
    app.state.buscador = None
    app.state.ejecutor = None
    app.state.memoria = None
    app.state.registro = RegistroEnRAM()  # sin DB: las trazas quedan en memoria del proceso
    app.state.chat = crear_chat(settings) if settings.gemini_api_key else None
    pool: AsyncConnectionPool | None = None
    if settings.database_url:
        pool = AsyncConnectionPool(
            settings.database_url.get_secret_value(), min_size=1, max_size=5, open=False
        )
        await pool.open()
        app.state.buscador = BuscadorPgvector(pool, crear_proveedor(settings))
        app.state.ejecutor = EjecutorHerramientas(
            contexto=ContextoHerramientas(pool, app.state.buscador, settings.rag_umbral)
        )
        app.state.memoria = MemoriaPostgres(pool)
        app.state.registro = RegistroPostgres(pool)
    yield
    if pool:
        await pool.close()


app = FastAPI(title="erp-support-agent", version=__version__, lifespan=lifespan)


# --- /health -------------------------------------------------------------------

class HealthResponse(BaseModel):
    """Contrato de respuesta de /health (FastAPI lo valida y lo publica en /docs)."""

    status: Literal["ok"]
    app: str
    environment: str
    version: str


# `Annotated[Settings, Depends(get_settings)]` = "inyéctame la config".
# FastAPI llama a get_settings() por nosotros; en tests podemos sustituirla.
SettingsDep = Annotated[Settings, Depends(get_settings)]


@app.get("/health", response_model=HealthResponse)
async def health(settings: SettingsDep) -> HealthResponse:
    """Liveness check: responde si el proceso está vivo. No toca DB ni LLM."""
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        environment=settings.environment,
        version=__version__,
    )


# --- /search -------------------------------------------------------------------

def get_buscador(request: Request) -> Buscador:
    buscador: Buscador | None = request.app.state.buscador
    if buscador is None:
        raise HTTPException(503, "Búsqueda no disponible: falta configurar DATABASE_URL")
    return buscador


BuscadorDep = Annotated[Buscador, Depends(get_buscador)]


class SearchResponse(BaseModel):
    pregunta: str
    modelo_embedding: str
    resultados: list[ResultadoBusqueda]


@app.get("/search", response_model=SearchResponse)
async def search(
    buscador: BuscadorDep,
    q: Annotated[str, Query(min_length=3, max_length=500, description="Pregunta en lenguaje natural")],
    k: Annotated[int, Query(ge=1, le=10, description="Cantidad de fragmentos a devolver")] = 4,
) -> SearchResponse:
    """Devuelve los k fragmentos de los manuales más parecidos en significado a `q`."""
    resultados = await buscador.buscar(q.strip(), k)
    return SearchResponse(pregunta=q, modelo_embedding=buscador.modelo, resultados=resultados)


# --- Observabilidad ---------------------------------------------------------------

def get_registro(request: Request) -> RegistroTrazas:
    return request.app.state.registro


RegistroDep = Annotated[RegistroTrazas, Depends(get_registro)]


def ms_desde(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


# --- /chat ---------------------------------------------------------------------

def get_chat(request: Request) -> ChatProvider:
    chat: ChatProvider | None = request.app.state.chat
    if chat is None:
        raise HTTPException(503, "Chat no disponible: falta configurar GEMINI_API_KEY")
    return chat


ChatDep = Annotated[ChatProvider, Depends(get_chat)]


class ChatRequest(BaseModel):
    pregunta: str = Field(min_length=3, max_length=1000, examples=["¿Puedo devolver un taladro usado?"])


@app.post("/chat", response_model=RespuestaChat)
async def chat(
    body: ChatRequest, buscador: BuscadorDep, llm: ChatDep, settings: SettingsDep,
    registro: RegistroDep, background: BackgroundTasks,
) -> RespuestaChat:
    """Responde usando SOLO los manuales, citando la fuente. Si no sabe, lo dice."""
    t0 = time.perf_counter()
    try:
        r = await responder(
            body.pregunta.strip(), buscador, llm, k=settings.rag_k, umbral=settings.rag_umbral
        )
    except (LLMError, EmbeddingError) as exc:
        # En errores se guarda YA: con HTTPException, FastAPI no corre las BackgroundTasks
        await registro.guardar(traza_de_error("chat", body.pregunta, exc, ms_desde(t0)))
        # 503 = "servicio no disponible por ahora": el cliente puede reintentar.
        raise HTTPException(503, "El servicio de IA no está disponible, intenta de nuevo.") from exc
    # La traza se guarda DESPUÉS de responder: el usuario no espera al log
    background.add_task(registro.guardar, traza_de_chat(
        body.pregunta, r, ms_desde(t0), settings.llm_model, SYSTEM_PROMPT))
    return r


# --- /agente --------------------------------------------------------------------

def get_ejecutor(request: Request) -> EjecutorHerramientas:
    ejecutor: EjecutorHerramientas | None = request.app.state.ejecutor
    if ejecutor is None:
        raise HTTPException(503, "Agente no disponible: falta configurar DATABASE_URL")
    return ejecutor


def get_memoria(request: Request) -> Memoria:
    memoria: Memoria | None = request.app.state.memoria
    if memoria is None:
        raise HTTPException(503, "Memoria no disponible: falta configurar DATABASE_URL")
    return memoria


EjecutorDep = Annotated[EjecutorHerramientas, Depends(get_ejecutor)]
MemoriaDep = Annotated[Memoria, Depends(get_memoria)]


class AgenteRequest(BaseModel):
    pregunta: str = Field(min_length=2, max_length=1000, examples=["¿Cómo va el pedido PED-2026-0003?"])
    conversacion_id: uuid.UUID | None = Field(
        default=None, description="Omitir para empezar una conversación nueva; enviarlo para continuarla."
    )


@app.post("/agente", response_model=RespuestaAgente)
async def agente(
    body: AgenteRequest, llm: ChatDep, ejecutor: EjecutorDep, memoria: MemoriaDep,
    settings: SettingsDep, registro: RegistroDep, background: BackgroundTasks,
) -> RespuestaAgente:
    """Agente con herramientas y memoria. Devuelve `conversacion_id` para continuar.
    Las acciones sensibles vuelven como `accion_pendiente` y se ejecutan solo vía
    POST /agente/confirmar."""
    t0 = time.perf_counter()
    try:
        r = await atender(
            body.pregunta.strip(), body.conversacion_id,
            llm=llm, ejecutor=ejecutor, memoria=memoria,
            presupuesto_tokens=settings.memoria_presupuesto_tokens,
            max_mensajes=settings.memoria_max_mensajes,
        )
    except ConversacionNoEncontrada as exc:
        raise HTTPException(404, "La conversación no existe.") from exc
    except (LLMError, EmbeddingError) as exc:
        # En errores se guarda YA: con HTTPException, FastAPI no corre las BackgroundTasks
        await registro.guardar(traza_de_error("agente", body.pregunta, exc, ms_desde(t0)))
        raise HTTPException(503, "El servicio de IA no está disponible, intenta de nuevo.") from exc
    background.add_task(registro.guardar, traza_de_agente(
        body.pregunta, r, ms_desde(t0), settings.llm_model, SYSTEM_AGENTE, r.conversacion_id))
    return r


class ConfirmarRequest(BaseModel):
    accion_id: str = Field(min_length=10, max_length=64)
    confirmar: bool


@app.post("/agente/confirmar", response_model=ResultadoConfirmacion)
async def confirmar_accion(
    body: ConfirmarRequest, ejecutor: EjecutorDep, memoria: MemoriaDep,
    registro: RegistroDep, background: BackgroundTasks,
) -> ResultadoConfirmacion:
    """El humano aprueba (o rechaza) una acción pendiente. Cada id sirve una sola vez."""
    t0 = time.perf_counter()
    resultado = await confirmar(body.accion_id, body.confirmar, ejecutor=ejecutor, memoria=memoria)
    if resultado is None:
        raise HTTPException(404, "La acción no existe, ya se usó o venció. Vuelve a pedirla.")
    background.add_task(registro.guardar, Traza(
        endpoint="confirmar",
        estado={"ejecutada": "ok", "fallida": "error"}.get(resultado.estado, resultado.estado),
        error="ReglaDeNegocio" if resultado.estado == "fallida" else None,
        herramientas=["crear_ticket"] if resultado.estado != "cancelada" else [],
        latencia_ms=ms_desde(t0),
    ))
    return resultado


# --- /metrics ---------------------------------------------------------------------

@app.get("/metrics")
async def metrics(
    registro: RegistroDep,
    horas: Annotated[int, Query(ge=1, le=720, description="Ventana de tiempo hacia atrás")] = 24,
) -> dict:
    """Métricas agregadas: volumen, errores, latencia (p50/p95), tokens, costo, fallback, tools."""
    return await registro.metricas(horas)


def run() -> None:
    """Arranca el servidor de desarrollo: `uv run erp-support-agent`."""
    import asyncio
    import sys

    import uvicorn

    if sys.platform == "win32":
        # psycopg async no funciona con el event loop por defecto de Windows (Proactor).
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())  # type: ignore[attr-defined]
    uvicorn.run("erp_support_agent.main:app", host="127.0.0.1", port=8000, reload=True)
