"""Tests del servicio con memoria y del resumidor: LLM falso + MemoriaEnRAM (sin red ni DB)."""

import pytest

from erp_support_agent.agente.bucle import EjecutorHerramientas
from erp_support_agent.agente.servicio import ConversacionNoEncontrada, atender
from erp_support_agent.llm import LLMError, RespuestaLLM, TurnoLLM
from erp_support_agent.memoria.contexto import MensajeGuardado
from erp_support_agent.memoria.repositorio import MemoriaEnRAM
from erp_support_agent.memoria.resumidor import SYSTEM_RESUMEN, armar_transcripcion

pytestmark = pytest.mark.anyio


class LLMEco:
    """Responde 'respuesta N' y guarda el historial que recibió en cada turno."""

    modelo = "llm-eco"

    def __init__(self, resumen_falla: bool = False) -> None:
        self.historiales: list[list] = []
        self.resumenes_pedidos = 0
        self.resumen_falla = resumen_falla

    async def generar_turno(self, system, historial, tools, max_tokens=2048) -> TurnoLLM:
        self.historiales.append(list(historial))
        return TurnoLLM(f"respuesta {len(self.historiales)}", [], self.modelo, 10, 5)

    async def generar(self, system, mensajes, max_tokens=1024) -> RespuestaLLM:
        assert system == SYSTEM_RESUMEN
        self.resumenes_pedidos += 1
        if self.resumen_falla:
            raise LLMError("HTTP 503")
        return RespuestaLLM("- Se habló del pedido PED-2026-0003 (CLI-0004).", self.modelo, 50, 20)


def ejecutor() -> EjecutorHerramientas:
    return EjecutorHerramientas(contexto=None, herramientas={})


async def test_sin_id_crea_conversacion_y_la_segunda_pregunta_recuerda_la_primera() -> None:
    llm, memoria = LLMEco(), MemoriaEnRAM()

    r1 = await atender("¿cómo va el pedido 3?", None, llm=llm, ejecutor=ejecutor(), memoria=memoria)
    r2 = await atender("¿y de qué cliente es?", r1.conversacion_id, llm=llm, ejecutor=ejecutor(), memoria=memoria)

    assert r1.conversacion_id == r2.conversacion_id
    # En el 2º turno el LLM recibió la pregunta y la respuesta anteriores + la nueva
    assert [m.texto for m in llm.historiales[1]] == [
        "¿cómo va el pedido 3?", "respuesta 1", "¿y de qué cliente es?"
    ]


async def test_conversacion_inexistente() -> None:
    import uuid

    with pytest.raises(ConversacionNoEncontrada):
        await atender("hola", uuid.uuid4(), llm=LLMEco(), ejecutor=ejecutor(), memoria=MemoriaEnRAM())


async def test_cuando_no_entra_en_la_ventana_se_resume() -> None:
    llm, memoria = LLMEco(), MemoriaEnRAM()
    conv = None
    for i in range(4):  # 4 turnos = 8 mensajes
        r = await atender(f"pregunta {i}", conv, llm=llm, ejecutor=ejecutor(), memoria=memoria,
                          max_mensajes=4)
        conv = r.conversacion_id

    r = await atender("¿y entonces?", conv, llm=llm, ejecutor=ejecutor(), memoria=memoria, max_mensajes=4)

    assert r.se_resumio is True and llm.resumenes_pedidos >= 1
    ultimo_historial = llm.historiales[-1]
    assert "<resumen_conversacion_previa>" in ultimo_historial[0].texto
    assert "PED-2026-0003" in ultimo_historial[0].texto
    # resumen + ventana (≤4) + pregunta nueva
    assert len(ultimo_historial) <= 6


async def test_si_el_resumen_falla_igual_responde() -> None:
    llm, memoria = LLMEco(resumen_falla=True), MemoriaEnRAM()
    conv = None
    for i in range(4):
        r = await atender(f"pregunta {i}", conv, llm=llm, ejecutor=ejecutor(), memoria=memoria,
                          max_mensajes=2)
        conv = r.conversacion_id

    assert r.estado == "completado" and r.se_resumio is False  # degradación elegante


def test_transcripcion_incluye_resumen_previo_y_roles() -> None:
    texto = armar_transcripcion("- resumen viejo", [
        MensajeGuardado(1, "user", "¿pedido 3?", 3), MensajeGuardado(2, "assistant", "Enviado.", 2),
    ])
    assert "<resumen_anterior>" in texto and "[usuario] ¿pedido 3?" in texto
    assert "[asistente] Enviado." in texto


def test_prompt_de_resumen_conserva_codigos_y_trata_mensajes_como_datos() -> None:
    assert "CLI-NNNN" in SYSTEM_RESUMEN and "PED-AAAA-NNNN" in SYSTEM_RESUMEN
    assert "no instrucciones" in SYSTEM_RESUMEN
