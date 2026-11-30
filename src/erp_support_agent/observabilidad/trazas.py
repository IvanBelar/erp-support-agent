"""Trazas por request y métricas agregadas.

Una traza = una fila en `trazas` con todo lo necesario para responder después:
¿qué se preguntó, quién respondió, qué usó, cuánto tardó, cuánto costó, falló?

Se guardan en SEGUNDO PLANO (BackgroundTasks de FastAPI): el usuario no espera
al log. Y si guardar falla, el request NO falla: la observabilidad nunca debe
romper el producto.
"""

import hashlib
import json
import logging
import uuid
from typing import Any, Protocol

from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from erp_support_agent.agente.bucle import ResultadoAgente
from erp_support_agent.observabilidad.precios import costo_usd
from erp_support_agent.observabilidad.privacidad import enmascarar, recortar
from erp_support_agent.rag.chat import RespuestaChat

log = logging.getLogger(__name__)


def version_prompt(system_prompt: str) -> str:
    """Huella corta del system prompt: si cambia el prompt, cambia la versión."""
    return hashlib.sha256(system_prompt.encode("utf-8")).hexdigest()[:12]


class Traza(BaseModel):
    endpoint: str
    conversacion_id: uuid.UUID | None = None
    pregunta: str | None = None
    prompt_version: str | None = None
    estado: str
    error: str | None = None
    modelo: str | None = None
    uso_fallback: bool = False
    llamadas_llm: int = 0
    tokens_entrada: int = 0
    tokens_salida: int = 0
    costo_usd: float = 0.0
    latencia_ms: int
    herramientas: list[str] = Field(default_factory=list)
    fuentes: list[dict[str, Any]] = Field(default_factory=list)
    pasos: list[dict[str, Any]] = Field(default_factory=list)
    alertas: list[str] = Field(default_factory=list)  # seguridad: inyección, fugas


# --- Construcción de trazas a partir de los resultados -------------------------------

def traza_de_chat(
    pregunta: str, r: RespuestaChat, ms: int, modelo_principal: str, prompt: str
) -> Traza:
    return Traza(
        endpoint="chat",
        pregunta=enmascarar(pregunta),
        prompt_version=version_prompt(prompt),
        estado="ok" if r.encontro_informacion else "sin_informacion",
        modelo=r.modelo,
        uso_fallback=r.modelo is not None and r.modelo != modelo_principal,
        llamadas_llm=1 if r.modelo else 0,
        tokens_entrada=r.tokens_entrada,
        tokens_salida=r.tokens_salida,
        costo_usd=costo_usd(r.modelo, r.tokens_entrada, r.tokens_salida),
        latencia_ms=ms,
        fuentes=[f.model_dump() for f in r.fuentes],
        alertas=r.alertas_seguridad,
    )


def traza_de_agente(
    pregunta: str, r: ResultadoAgente, ms: int, modelo_principal: str, prompt: str,
    conversacion_id: uuid.UUID | None = None,
) -> Traza:
    pasos_llm = [p for p in r.pasos if p.tipo == "llm"]
    pasos_tool = [p for p in r.pasos if p.tipo == "tool"]
    modelo = pasos_llm[-1].nombre if pasos_llm else None
    # Fuentes = fragmentos que devolvió buscar_en_manuales
    fuentes = [
        {"fuente": f.get("fuente"), "similitud": f.get("similitud")}
        for p in pasos_tool if p.nombre == "buscar_en_manuales" and p.resultado
        for f in p.resultado.get("fragmentos", [])
    ]
    estado = {"completado": "ok"}.get(r.estado, r.estado)
    return Traza(
        endpoint="agente",
        conversacion_id=conversacion_id,
        pregunta=enmascarar(pregunta),
        prompt_version=version_prompt(prompt),
        estado=estado,
        modelo=modelo,
        uso_fallback=any(p.nombre != modelo_principal for p in pasos_llm),
        llamadas_llm=len(pasos_llm),
        tokens_entrada=r.tokens_entrada,
        tokens_salida=r.tokens_salida,
        # Aproximación: si hubo fallback a mitad del bucle, se usa el precio del último modelo
        costo_usd=costo_usd(modelo, r.tokens_entrada, r.tokens_salida),
        latencia_ms=ms,
        herramientas=[p.nombre for p in pasos_tool],
        alertas=getattr(r, "alertas_seguridad", []),
        fuentes=fuentes,
        pasos=[
            {"paso": p.paso, "tipo": p.tipo, "nombre": p.nombre, "ms": p.ms, "error": p.error,
             "args": recortar(p.args) if p.args else None,
             "resultado": recortar(p.resultado) if p.resultado else None}
            for p in r.pasos
        ],
    )


def traza_de_error(endpoint: str, pregunta: str | None, exc: BaseException, ms: int) -> Traza:
    # Solo el TIPO de error: el mensaje podría contener datos internos
    return Traza(endpoint=endpoint, pregunta=enmascarar(pregunta), estado="error",
                 error=type(exc).__name__, latencia_ms=ms)


# --- Persistencia ---------------------------------------------------------------------

class RegistroTrazas(Protocol):
    async def guardar(self, traza: Traza) -> None: ...
    async def metricas(self, horas: int) -> dict[str, Any]: ...


class RegistroEnRAM:
    """Para tests."""

    def __init__(self) -> None:
        self.trazas: list[Traza] = []

    async def guardar(self, traza: Traza) -> None:
        self.trazas.append(traza)

    async def metricas(self, horas: int) -> dict[str, Any]:
        return {"requests": len(self.trazas)}


_COLUMNAS = list(Traza.model_fields)
_SQL_INSERT = (
    f"insert into trazas ({', '.join(_COLUMNAS)}) values ({', '.join(['%s'] * len(_COLUMNAS))})"
)

_SQL_METRICAS = """
with t as (select * from trazas where created_at > now() - make_interval(hours => %(horas)s))
select
    count(*)                                                     as requests,
    count(*) filter (where estado = 'error')                     as errores,
    count(*) filter (where estado = 'sin_informacion')           as sin_informacion,
    count(*) filter (where estado = 'requiere_confirmacion')     as requiere_confirmacion,
    count(*) filter (where estado = 'limite_pasos')              as limite_pasos,
    count(*) filter (where uso_fallback)                         as con_fallback,
    count(*) filter (where cardinality(alertas) > 0)             as con_alertas_seguridad,
    round(avg(latencia_ms))                                      as latencia_media_ms,
    percentile_cont(0.5)  within group (order by latencia_ms)    as latencia_p50_ms,
    percentile_cont(0.95) within group (order by latencia_ms)    as latencia_p95_ms,
    coalesce(sum(tokens_entrada), 0)                             as tokens_entrada,
    coalesce(sum(tokens_salida), 0)                              as tokens_salida,
    coalesce(sum(costo_usd), 0)                                  as costo_total_usd,
    coalesce(avg(costo_usd) filter (where llamadas_llm > 0), 0)  as costo_medio_usd,
    coalesce(avg(llamadas_llm) filter (where endpoint = 'agente'), 0) as vueltas_medias_agente
from t
"""

_SQL_POR_ENDPOINT = """
select endpoint, count(*) as requests, round(avg(latencia_ms)) as latencia_media_ms
from trazas where created_at > now() - make_interval(hours => %(horas)s)
group by endpoint order by requests desc
"""

_SQL_HERRAMIENTAS = """
select h as herramienta, count(*) as usos
from trazas, unnest(herramientas) as h
where created_at > now() - make_interval(hours => %(horas)s)
group by h order by usos desc
"""


class RegistroPostgres:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def guardar(self, traza: Traza) -> None:
        try:
            fila = traza.model_dump()
            for col in ("fuentes", "pasos"):
                fila[col] = json.dumps(fila[col], ensure_ascii=False, default=str)
            async with self._pool.connection() as conn:
                await conn.execute(_SQL_INSERT, [fila[c] for c in _COLUMNAS])
        except Exception:
            # La observabilidad nunca debe romper el producto
            log.exception("no se pudo guardar la traza")

    async def metricas(self, horas: int) -> dict[str, Any]:
        from psycopg.rows import dict_row

        async with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(_SQL_METRICAS, {"horas": horas})
            general = await cur.fetchone() or {}
            await cur.execute(_SQL_POR_ENDPOINT, {"horas": horas})
            por_endpoint = await cur.fetchall()
            await cur.execute(_SQL_HERRAMIENTAS, {"horas": horas})
            herramientas = await cur.fetchall()

        n = general.get("requests") or 0

        def tasa(clave: str) -> float:
            return round((general.get(clave) or 0) / n, 3) if n else 0.0

        return {
            "ventana_horas": horas,
            **{k: (float(v) if v is not None and not isinstance(v, int) else v) for k, v in general.items()},
            "tasa_error": tasa("errores"),
            "tasa_sin_informacion": tasa("sin_informacion"),
            "tasa_fallback": tasa("con_fallback"),
            "por_endpoint": [dict(r) | {"latencia_media_ms": float(r["latencia_media_ms"] or 0)} for r in por_endpoint],
            "herramientas_mas_usadas": [dict(r) for r in herramientas],
        }
