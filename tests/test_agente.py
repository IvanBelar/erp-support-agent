"""Tests del bucle del agente con un LLM 'guionado' y herramientas falsas: sin red ni DB."""

import asyncio
from datetime import date

import pytest
from pydantic import BaseModel

from erp_support_agent.agente.bucle import EjecutorHerramientas, ejecutar_agente
from erp_support_agent.agente.herramientas import Herramienta
from erp_support_agent.llm import LlamadaTool, ResultadoTool, TurnoLLM

pytestmark = pytest.mark.anyio


class LLMGuionado:
    """Devuelve los turnos en el orden dado y guarda el historial que recibió en cada vuelta."""

    modelo = "llm-guionado"

    def __init__(self, *turnos: TurnoLLM) -> None:
        self.turnos = list(turnos)
        self.historiales: list[list] = []
        self.system = ""

    async def generar_turno(self, system, historial, tools, max_tokens=2048) -> TurnoLLM:
        self.system = system
        self.historiales.append(list(historial))
        return self.turnos.pop(0)


def turno(texto: str = "", *llamadas: LlamadaTool) -> TurnoLLM:
    return TurnoLLM(texto, list(llamadas), "llm-guionado", 10, 5)


class PedidoArgs(BaseModel):
    numero: str


class TicketArgs(BaseModel):
    asunto: str


async def pedido_ok(_ctx, args: PedidoArgs) -> dict:
    return {"encontrado": True, "numero": args.numero, "estado": "enviado"}


async def lenta(_ctx, args) -> dict:
    await asyncio.sleep(1)
    return {}


async def rota(_ctx, args) -> dict:
    raise RuntimeError("password=secreta en el stacktrace")


async def no_deberia_ejecutarse(_ctx, args) -> dict:
    raise AssertionError("una herramienta sensible se ejecutó sin confirmación")


def ejecutor(**extra) -> EjecutorHerramientas:
    herramientas = {
        "estado_pedido": Herramienta("estado_pedido", "Estado de un pedido", PedidoArgs, pedido_ok),
        "crear_ticket": Herramienta("crear_ticket", "Crea ticket", TicketArgs, no_deberia_ejecutarse, sensible=True),
        "lenta": Herramienta("lenta", "Tarda", PedidoArgs, lenta),
        "rota": Herramienta("rota", "Falla", PedidoArgs, rota),
    }
    return EjecutorHerramientas(contexto=None, herramientas=herramientas, **extra)


async def test_respuesta_directa_sin_tools() -> None:
    r = await ejecutar_agente("hola", LLMGuionado(turno("¡Hola!")), ejecutor())
    assert (r.estado, r.respuesta, len(r.pasos)) == ("completado", "¡Hola!", 1)


async def test_usa_una_tool_y_le_devuelve_el_resultado_al_llm() -> None:
    llm = LLMGuionado(
        turno("", LlamadaTool("estado_pedido", {"numero": "PED-2026-0003"})),
        turno("El pedido está enviado."),
    )
    r = await ejecutar_agente("¿y el pedido 3?", llm, ejecutor(), hoy=date(2026, 11, 30))

    assert r.estado == "completado" and r.respuesta == "El pedido está enviado."
    assert [p.tipo for p in r.pasos] == ["llm", "tool", "llm"]
    assert r.pasos[1].resultado == {"encontrado": True, "numero": "PED-2026-0003", "estado": "enviado"}
    # En la 2ª vuelta el LLM recibió el resultado de la tool
    ultimo = llm.historiales[1][-1]
    assert isinstance(ultimo, list) and isinstance(ultimo[0], ResultadoTool)
    assert "2026-11-30" in llm.system  # la fecha de hoy va en el system prompt
    assert (r.tokens_entrada, r.tokens_salida) == (20, 10)


async def test_args_invalidos_se_informan_al_llm_para_que_corrija() -> None:
    llm = LLMGuionado(
        turno("", LlamadaTool("estado_pedido", {"nro": "3"})),          # falta 'numero'
        turno("", LlamadaTool("estado_pedido", {"numero": "PED-2026-0003"})),
        turno("Listo."),
    )
    r = await ejecutar_agente("pedido 3", llm, ejecutor())

    assert r.pasos[1].error == "Argumentos inválidos."
    assert "numero" in str(r.pasos[1].resultado["detalle"])
    assert r.pasos[3].error is None and r.estado == "completado"


async def test_tool_inexistente() -> None:
    llm = LLMGuionado(turno("", LlamadaTool("borrar_todo", {})), turno("No puedo hacer eso."))
    r = await ejecutar_agente("borra todo", llm, ejecutor())
    assert "no existe" in r.pasos[1].error


async def test_timeout_de_herramienta() -> None:
    llm = LLMGuionado(turno("", LlamadaTool("lenta", {"numero": "x"})), turno("Tardó mucho."))
    r = await ejecutar_agente("x", llm, ejecutor(timeout_s=0.05))
    assert "tardó demasiado" in r.pasos[1].error


async def test_excepcion_de_herramienta_no_filtra_detalles_al_llm() -> None:
    llm = LLMGuionado(turno("", LlamadaTool("rota", {"numero": "x"})), turno("Hubo un error."))
    r = await ejecutar_agente("x", llm, ejecutor())
    assert r.pasos[1].error == "Error interno al ejecutar rota."
    assert "secreta" not in str(llm.historiales[1])


async def test_herramienta_sensible_no_se_ejecuta_y_queda_pendiente() -> None:
    llm = LLMGuionado(turno("Voy a crear el ticket.", LlamadaTool("crear_ticket", {"asunto": "Demora"})))
    r = await ejecutar_agente("crea un ticket", llm, ejecutor())

    assert r.estado == "requiere_confirmacion"
    assert r.accion_pendiente.herramienta == "crear_ticket"
    assert r.accion_pendiente.args == {"asunto": "Demora"}


async def test_limite_de_pasos_corta_bucles_infinitos() -> None:
    siempre_pide = [turno("", LlamadaTool("estado_pedido", {"numero": "x"})) for _ in range(10)]
    r = await ejecutar_agente("x", LLMGuionado(*siempre_pide), ejecutor(), max_pasos=3)

    assert r.estado == "limite_pasos"
    assert sum(p.tipo == "llm" for p in r.pasos) == 3
