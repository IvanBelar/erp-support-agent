"""Tests de INTEGRACIÓN: herramientas contra Supabase real (datos del seed).

No corren por defecto. Para ejecutarlos:
    $env:RUN_INTEGRATION=1; uv run pytest tests/integracion
"""

import os
from collections.abc import AsyncIterator

import pytest
from psycopg_pool import AsyncConnectionPool

from erp_support_agent.agente.herramientas import (
    ContextoHerramientas,
    BuscarClienteArgs,
    ConsultarStockArgs,
    CrearTicketArgs,
    EstadoPedidoArgs,
    buscar_cliente,
    consultar_stock,
    crear_ticket,
    estado_pedido,
)
from erp_support_agent.config import Settings

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(os.getenv("RUN_INTEGRATION") != "1", reason="RUN_INTEGRATION=1 para correrlos"),
]


@pytest.fixture
async def pool() -> AsyncIterator[ContextoHerramientas]:
    url = Settings().database_url  # lee el .env real
    assert url, "falta DATABASE_URL"
    async with AsyncConnectionPool(url.get_secret_value(), min_size=1, max_size=2) as p:
        yield ContextoHerramientas(pool=p)


async def disp(pool, consulta: str) -> str:
    r = await consultar_stock(pool, ConsultarStockArgs(consulta=consulta))
    return r["productos"][0]["disponibilidad"]


async def test_stock_cubre_todos_los_casos_del_seed(pool) -> None:
    assert await disp(pool, "TAL-VOL-650") == "inmediata"
    assert await disp(pool, "TAL-FER-850") == "sobre_pedido"
    assert await disp(pool, "sierra circular") == "sobre_pedido"
    assert await disp(pool, "hidrolavadora") == "agotado"
    assert await disp(pool, "TAL-VOL-500") == "discontinuado"


async def test_stock_busca_por_varias_palabras(pool) -> None:
    r = await consultar_stock(pool, ConsultarStockArgs(consulta="amoladora 230"))
    assert [p["sku"] for p in r["productos"]] == ["AMO-KRO-230"]


async def test_stock_inexistente_lo_dice_explicitamente(pool) -> None:
    r = await consultar_stock(pool, ConsultarStockArgs(consulta="motosierra nuclear"))
    assert r == {"encontrado": False, "productos": []}


async def test_cliente_ambiguo(pool) -> None:
    r = await buscar_cliente(pool, BuscarClienteArgs(consulta="tornillo"))
    assert r["ambiguo"] is True
    assert [c["codigo"] for c in r["clientes"]] == ["CLI-0001", "CLI-0002"]
    assert "email" not in r["clientes"][0]  # minimización de datos


async def test_cliente_por_cuit(pool) -> None:
    r = await buscar_cliente(pool, BuscarClienteArgs(consulta="30-71234567-1"))
    assert r["clientes"][0]["codigo"] == "CLI-0003" and "ambiguo" not in r


async def test_estado_pedido_con_items_y_dias(pool) -> None:
    r = await estado_pedido(pool, EstadoPedidoArgs(numero="ped-2026-0008"))
    assert r["estado"] == "entregado"
    assert r["dias_desde_el_pedido"] > 60
    assert {i["sku"] for i in r["items"]} == {"SIE-FER-CAL", "LIJ-AND-ORB"}


async def test_estado_pedido_inexistente(pool) -> None:
    assert (await estado_pedido(pool, EstadoPedidoArgs(numero="PED-2026-9999")))["encontrado"] is False


async def test_crear_ticket_valida_reglas_de_negocio(pool) -> None:
    sin_pedido = await crear_ticket(pool, CrearTicketArgs(
        codigo_cliente="CLI-0001", categoria="garantia", asunto="No enciende", descripcion="El taladro no enciende."))
    assert sin_pedido["creado"] is False and "obligatorio" in sin_pedido["error"]

    pedido_ajeno = await crear_ticket(pool, CrearTicketArgs(
        codigo_cliente="CLI-0001", categoria="envio", asunto="Demora", descripcion="No llegó el pedido.",
        numero_pedido="PED-2026-0003"))  # es de CLI-0004
    assert pedido_ajeno["creado"] is False and "no pertenece" in pedido_ajeno["error"]


async def test_crear_ticket_ok_y_limpieza(pool) -> None:
    r = await crear_ticket(pool, CrearTicketArgs(
        codigo_cliente="CLI-0005", categoria="consulta", asunto="Test de integración",
        descripcion="Ticket creado por un test automático; se borra al final."))
    try:
        assert r["creado"] is True and r["numero"].startswith("TCK-")
    finally:
        async with pool.pool.connection() as conn:
            await conn.execute("delete from tickets where numero = %s", (r.get("numero"),))
