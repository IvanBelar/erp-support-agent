"""Orquesta un turno de conversación: memoria → contexto → agente → memoria.

    1. Crear o cargar la conversación.
    2. Context builder: ventana de mensajes recientes + qué hay que resumir.
    3. Si hay mensajes viejos fuera de la ventana → resumirlos (y guardar el resumen).
    4. Ejecutar el agente con el historial construido.
    5. Guardar pregunta y respuesta; si hay acción sensible, guardarla como pendiente.
"""

import logging
import uuid

from pydantic import BaseModel

from erp_support_agent.agente.bucle import (
    SYSTEM_AGENTE,
    EjecutorHerramientas,
    ResultadoAgente,
    ejecutar_agente,
)
from erp_support_agent.agente.confirmaciones import ResultadoConfirmacion, resolver
from erp_support_agent.llm import ChatProvider, LLMError
from erp_support_agent.memoria.contexto import construir_contexto
from erp_support_agent.memoria.repositorio import Memoria
from erp_support_agent.memoria.resumidor import resumir
from erp_support_agent.seguridad import detectar_inyeccion, proteger_respuesta

log = logging.getLogger(__name__)


class ConversacionNoEncontrada(Exception):
    pass


class RespuestaAgente(ResultadoAgente):
    conversacion_id: uuid.UUID
    tokens_contexto: int = 0       # cuánto "pesó" la memoria enviada (estimado)
    se_resumio: bool = False
    alertas_seguridad: list[str] = []


async def atender(
    pregunta: str,
    conversacion_id: uuid.UUID | None,
    *,
    llm: ChatProvider,
    ejecutor: EjecutorHerramientas,
    memoria: Memoria,
    presupuesto_tokens: int = 1500,
    max_mensajes: int = 10,
) -> RespuestaAgente:
    if conversacion_id is None:
        conversacion_id = await memoria.crear_conversacion()
    elif not await memoria.existe(conversacion_id):
        raise ConversacionNoEncontrada(conversacion_id)

    estado = await memoria.cargar(conversacion_id)
    ctx = construir_contexto(estado, presupuesto_tokens, max_mensajes)

    se_resumio = False
    if ctx.a_resumir:
        try:
            nuevo = await resumir(llm, estado.resumen, ctx.a_resumir)
            await memoria.guardar_resumen(conversacion_id, nuevo, ctx.a_resumir[-1].seq)
            # Reconstruir con el resumen nuevo (los mensajes resumidos ya no se cargan)
            ctx = construir_contexto(await memoria.cargar(conversacion_id), presupuesto_tokens, max_mensajes)
            se_resumio = True
        except LLMError:
            # Degradación elegante: si el resumen falla, se responde igual con la ventana
            # (los mensajes viejos quedan fuera esta vez y se reintenta en el próximo turno).
            log.warning("no se pudo resumir la conversación %s", conversacion_id)

    # Seguridad ①: registrar (no bloquear) entradas con forma de prompt injection
    alertas = [f"entrada:{a}" for a in detectar_inyeccion(pregunta)]
    if alertas:
        log.warning("posible prompt injection en %s: %s", conversacion_id, alertas)

    resultado = await ejecutar_agente(pregunta, llm, ejecutor, historial_previo=ctx.historial)

    # Seguridad ④: revisar la salida ANTES de guardarla en memoria (si no, la fuga
    # quedaría en el historial y se reenviaría en los turnos siguientes)
    resultado.respuesta, alertas_salida = proteger_respuesta(resultado.respuesta, [SYSTEM_AGENTE])
    if alertas_salida:
        alertas.extend(alertas_salida)
        log.warning("respuesta bloqueada en %s: %s", conversacion_id, alertas_salida)
        resultado.accion_pendiente = None
        resultado.estado = "completado"

    await memoria.agregar_mensajes(conversacion_id, [("user", pregunta), ("assistant", resultado.respuesta)])
    if resultado.accion_pendiente:
        resultado.accion_pendiente = await memoria.guardar_accion(conversacion_id, resultado.accion_pendiente)

    return RespuestaAgente(
        **resultado.model_dump(),
        conversacion_id=conversacion_id,
        tokens_contexto=ctx.tokens_estimados,
        se_resumio=se_resumio,
        alertas_seguridad=alertas,
    )


async def confirmar(
    accion_id: str, aprobar: bool, *, ejecutor: EjecutorHerramientas, memoria: Memoria
) -> ResultadoConfirmacion | None:
    tomada = await memoria.tomar_accion(accion_id)
    if tomada is None:
        return None
    conversacion_id, accion = tomada
    resultado = await resolver(accion, aprobar, ejecutor)
    # Que la conversación "recuerde" el desenlace: el agente podrá decir qué ticket se creó
    await memoria.agregar_mensajes(conversacion_id, [
        ("user", "Confirmo la acción." if aprobar else "No, cancela la acción."),
        ("assistant", resultado.mensaje),
    ])
    return resultado
