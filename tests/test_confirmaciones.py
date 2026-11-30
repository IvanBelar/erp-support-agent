"""Tests de human-in-the-loop, RAG como herramienta y endpoints /agente: sin red ni DB."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from erp_support_agent.agente.bucle import AccionPendiente, EjecutorHerramientas, resumen_confirmacion
from erp_support_agent.agente.confirmaciones import resolver
from erp_support_agent.agente.herramientas import (
    BuscarEnManualesArgs,
    ContextoHerramientas,
    Herramienta,
    buscar_en_manuales,
)
from erp_support_agent.llm import LlamadaTool, TurnoLLM
from erp_support_agent.main import app, get_chat, get_ejecutor, get_memoria
from erp_support_agent.memoria.repositorio import MemoriaEnRAM
from erp_support_agent.rag.busqueda import ResultadoBusqueda

pytestmark = pytest.mark.anyio


def accion() -> AccionPendiente:
    return AccionPendiente(herramienta="crear_ticket", args={"asunto": "Demora"})


def test_resumen_de_ticket_es_legible_y_viene_de_los_args() -> None:
    texto = resumen_confirmacion(AccionPendiente(herramienta="crear_ticket", args={
        "codigo_cliente": "cli-0004", "categoria": "envio", "prioridad": "media",
        "asunto": "No llega", "descripcion": "El pedido no llegó.", "numero_pedido": "ped-2026-0003",
    }))
    assert "ticket de **envio**" in texto and "CLI-0004" in texto and "PED-2026-0003" in texto
    assert texto.endswith("¿Confirmas?")


# --- resolver() ------------------------------------------------------------------

class TicketArgs(BaseModel):
    asunto: str


def ejecutor_con(resultado: dict, llamadas: list) -> EjecutorHerramientas:
    async def crear(_ctx, args: TicketArgs) -> dict:
        llamadas.append(args.asunto)
        return resultado

    h = Herramienta("crear_ticket", "Crea", TicketArgs, crear, sensible=True)
    return EjecutorHerramientas(contexto=None, herramientas={"crear_ticket": h})


TICKET_OK = {"creado": True, "numero": "TCK-0007", "estado": "abierto", "prioridad": "media"}


async def test_rechazar_no_ejecuta_nada() -> None:
    llamadas: list = []
    r = await resolver(accion(), False, ejecutor_con({}, llamadas))
    assert r.estado == "cancelada" and llamadas == []


async def test_confirmar_ejecuta_con_los_args_guardados() -> None:
    llamadas: list = []
    r = await resolver(accion(), True, ejecutor_con(TICKET_OK, llamadas))
    assert r.estado == "ejecutada" and "TCK-0007" in r.mensaje
    assert llamadas == ["Demora"]


async def test_confirmar_con_error_de_negocio() -> None:
    r = await resolver(accion(), True, ejecutor_con({"creado": False, "error": "No existe el cliente"}, []))
    assert r.estado == "fallida" and "No existe el cliente" in r.mensaje


# --- buscar_en_manuales ------------------------------------------------------------

class BuscadorFalso:
    modelo = "emb"

    def __init__(self, sim: float) -> None:
        self.sim = sim

    async def buscar(self, pregunta: str, k: int) -> list[ResultadoBusqueda]:
        return [ResultadoBusqueda(documento="devoluciones", titulo="Política de devoluciones",
                                  version="1.2", seccion="Plazo", chunk_index=0,
                                  contenido="10 días corridos", similitud=self.sim)]


async def test_manuales_devuelve_fuente_citable_si_supera_el_umbral() -> None:
    ctx = ContextoHerramientas(pool=None, buscador=BuscadorFalso(0.75), umbral_rag=0.68)
    r = await buscar_en_manuales(ctx, BuscarEnManualesArgs(consulta="plazo de devolución"))
    assert r["fragmentos"][0]["fuente"] == "Política de devoluciones v1.2 > Plazo"


async def test_manuales_bajo_el_umbral_dice_que_no_esta() -> None:
    ctx = ContextoHerramientas(pool=None, buscador=BuscadorFalso(0.50), umbral_rag=0.68)
    r = await buscar_en_manuales(ctx, BuscarEnManualesArgs(consulta="capital de Francia"))
    assert r["encontrado"] is False


# --- Endpoints ---------------------------------------------------------------------

class LLMQuiereTicket:
    modelo = "llm"

    async def generar_turno(self, system, historial, tools, max_tokens=2048) -> TurnoLLM:
        return TurnoLLM("", [LlamadaTool("crear_ticket", {"asunto": "Demora"})], "llm", 1, 1)


@pytest.fixture
def client() -> Iterator[tuple[TestClient, list, MemoriaEnRAM]]:
    llamadas: list = []
    memoria = MemoriaEnRAM()
    app.dependency_overrides[get_chat] = lambda: LLMQuiereTicket()
    app.dependency_overrides[get_ejecutor] = lambda: ejecutor_con(TICKET_OK, llamadas)
    app.dependency_overrides[get_memoria] = lambda: memoria
    with TestClient(app) as c:
        yield c, llamadas, memoria
    app.dependency_overrides.clear()


def test_flujo_completo_pedir_y_confirmar(client) -> None:
    c, llamadas, memoria = client
    r = c.post("/agente", json={"pregunta": "crea un ticket por demora"}).json()

    assert r["estado"] == "requiere_confirmacion" and llamadas == []  # todavía nada
    accion_id, conv_id = r["accion_pendiente"]["id"], r["conversacion_id"]

    conf = c.post("/agente/confirmar", json={"accion_id": accion_id, "confirmar": True})
    assert conf.status_code == 200 and conf.json()["estado"] == "ejecutada"
    assert llamadas == ["Demora"]

    # Reusar el mismo id → 404 (no se puede crear el ticket dos veces)
    assert c.post("/agente/confirmar", json={"accion_id": accion_id, "confirmar": True}).status_code == 404

    # La conversación recuerda el desenlace
    textos = [m.texto for m in next(iter(memoria.conversaciones.values()))["mensajes"]]
    assert textos[-1].startswith("Ticket TCK-0007 creado")
    assert conv_id == str(next(iter(memoria.conversaciones)))


def test_confirmar_id_inventado_da_404(client) -> None:
    c, _, _ = client
    r = c.post("/agente/confirmar", json={"accion_id": "id-que-no-existe-123", "confirmar": True})
    assert r.status_code == 404


def test_conversacion_inexistente_da_404(client) -> None:
    c, _, _ = client
    r = c.post("/agente", json={"pregunta": "hola", "conversacion_id": "00000000-0000-4000-8000-000000000000"})
    assert r.status_code == 404
