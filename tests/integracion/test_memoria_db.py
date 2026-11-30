"""Tests de INTEGRACIÓN del repositorio de memoria contra Supabase real.

    $env:RUN_INTEGRATION=1; uv run pytest tests/integracion
Cada test crea su propia conversación y la borra al final (on delete cascade).
"""

import asyncio
import os
import uuid
from collections.abc import AsyncIterator

import pytest
from psycopg_pool import AsyncConnectionPool

from erp_support_agent.agente.bucle import AccionPendiente
from erp_support_agent.config import Settings
from erp_support_agent.memoria.repositorio import MemoriaPostgres

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="RUN_INTEGRATION=1 para correrlos"),
]


@pytest.fixture
async def memoria() -> AsyncIterator[tuple[MemoriaPostgres, uuid.UUID]]:
    url = Settings().database_url
    assert url
    async with AsyncConnectionPool(url.get_secret_value(), min_size=1, max_size=3) as pool:
        mem = MemoriaPostgres(pool)
        conv = await mem.crear_conversacion()
        try:
            yield mem, conv
        finally:
            async with pool.connection() as conn:
                await conn.execute("delete from conversaciones where id = %s", (conv,))


async def test_guardar_y_cargar_mensajes_en_orden(memoria) -> None:
    mem, conv = memoria
    await mem.agregar_mensajes(conv, [("user", "¿y el pedido 3?"), ("assistant", "Está enviado.")])
    await mem.agregar_mensajes(conv, [("user", "gracias"), ("assistant", "¡De nada!")])

    estado = await mem.cargar(conv)
    assert [(m.seq, m.rol) for m in estado.mensajes] == [
        (1, "user"), (2, "assistant"), (3, "user"), (4, "assistant")
    ]
    assert estado.mensajes[1].tokens > 0


async def test_resumen_oculta_los_mensajes_ya_resumidos(memoria) -> None:
    mem, conv = memoria
    await mem.agregar_mensajes(conv, [("user", "a"), ("assistant", "b"), ("user", "c"), ("assistant", "d")])
    await mem.guardar_resumen(conv, "Resumen de a y b", hasta_seq=2)

    estado = await mem.cargar(conv)
    assert estado.resumen == "Resumen de a y b"
    assert [m.seq for m in estado.mensajes] == [3, 4]


async def test_existe(memoria) -> None:
    mem, conv = memoria
    assert await mem.existe(conv) is True
    assert await mem.existe(uuid.uuid4()) is False


async def test_accion_pendiente_se_usa_una_sola_vez_aun_en_paralelo(memoria) -> None:
    mem, conv = memoria
    guardada = await mem.guardar_accion(conv, AccionPendiente(herramienta="crear_ticket", args={"asunto": "x"}))

    # Dos confirmaciones simultáneas: solo una puede ganar
    r1, r2 = await asyncio.gather(mem.tomar_accion(guardada.id), mem.tomar_accion(guardada.id))

    ganadores = [r for r in (r1, r2) if r is not None]
    assert len(ganadores) == 1
    conv_id, accion = ganadores[0]
    assert conv_id == conv and accion.args == {"asunto": "x"}


async def test_accion_vencida(memoria) -> None:
    mem, conv = memoria
    guardada = await mem.guardar_accion(conv, AccionPendiente(herramienta="crear_ticket", args={}), ttl_s=-1)
    assert await mem.tomar_accion(guardada.id) is None
