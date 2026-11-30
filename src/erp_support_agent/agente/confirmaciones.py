"""Human-in-the-loop: resolver una acción sensible que una persona aprobó o rechazó.

Las acciones pendientes se guardan en la memoria de la conversación
(tabla acciones_pendientes: id aleatorio, uso único, vencimiento). Al confirmar se
ejecuta EXACTAMENTE con los args guardados: el LLM ya no interviene.
"""

from pydantic import BaseModel

from erp_support_agent.agente.bucle import AccionPendiente, EjecutorHerramientas
from erp_support_agent.llm import LlamadaTool


class ResultadoConfirmacion(BaseModel):
    estado: str          # "ejecutada" | "cancelada" | "fallida"
    mensaje: str
    resultado: dict | None = None


async def resolver(
    accion: AccionPendiente, confirmar: bool, ejecutor: EjecutorHerramientas
) -> ResultadoConfirmacion:
    if not confirmar:
        return ResultadoConfirmacion(estado="cancelada", mensaje="Acción cancelada. No se creó nada.")

    # Se vuelve a validar: defensa en profundidad (el schema pudo cambiar desde que se guardó)
    herramienta, args = ejecutor.validar(LlamadaTool(accion.herramienta, accion.args))
    resultado = await ejecutor.ejecutar(herramienta, args)

    if resultado.get("creado"):
        return ResultadoConfirmacion(
            estado="ejecutada",
            mensaje=f"Ticket {resultado['numero']} creado (estado {resultado['estado']}, "
                    f"prioridad {resultado['prioridad']}).",
            resultado=resultado,
        )
    return ResultadoConfirmacion(
        estado="fallida",
        mensaje=f"No se pudo ejecutar: {resultado.get('error', 'error desconocido')}",
        resultado=resultado,
    )
