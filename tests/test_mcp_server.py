"""Tests del servidor MCP: qué herramientas expone y con qué permisos (sin red ni DB).

El módulo registra las tools al importarse, así que lo recargamos con distintas
variables de entorno para probar las dos configuraciones.
"""

import importlib

import pytest

import erp_support_agent.mcp_server as servidor

pytestmark = pytest.mark.anyio


async def tools_con(monkeypatch: pytest.MonkeyPatch, escritura: str) -> dict:
    monkeypatch.setenv("MCP_PERMITIR_ESCRITURA", escritura)  # las env vars ganan sobre el .env
    modulo = importlib.reload(servidor)
    return {t.name: t for t in await modulo.mcp.list_tools()}


async def test_por_defecto_solo_lectura(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = await tools_con(monkeypatch, "false")

    assert set(tools) == {"consultar_stock", "buscar_cliente", "estado_pedido", "buscar_en_manuales"}
    assert all(t.annotations.read_only_hint for t in tools.values())


async def test_escritura_solo_si_se_habilita(monkeypatch: pytest.MonkeyPatch) -> None:
    tools = await tools_con(monkeypatch, "true")

    assert "crear_ticket" in tools
    assert tools["crear_ticket"].annotations.read_only_hint is False
    assert "espera su OK" in tools["crear_ticket"].description


async def test_descripciones_y_schema_salen_de_la_misma_fuente(monkeypatch: pytest.MonkeyPatch) -> None:
    from erp_support_agent.agente.herramientas import HERRAMIENTAS

    tools = await tools_con(monkeypatch, "false")
    assert tools["estado_pedido"].description == HERRAMIENTAS["estado_pedido"].descripcion
    assert "PED-AAAA-NNNN" in str(tools["estado_pedido"].input_schema)
