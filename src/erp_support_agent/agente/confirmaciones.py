"""Human-in-the-loop: acciones sensibles que esperan la confirmación de una persona.

Flujo:
1. El agente quiere ejecutar crear_ticket → el bucle la devuelve como pendiente.
2. Se guarda aquí con un id aleatorio y un vencimiento (TTL).
3. El usuario confirma → se ejecuta EXACTAMENTE con los args guardados (el LLM ya no
   interviene: no puede cambiar nada entre lo que el humano vio y lo que se ejecuta).

Limitación conocida: vive en memoria del proceso. Si el servidor se reinicia, las
pendientes se pierden; y con varios workers no se comparten. En la etapa 6 se
persisten en Supabase junto con la conversación.
"""

import secrets
import time
from collections.abc import Callable

from pydantic import BaseModel

from erp_support_agent.agente.bucle import AccionPendiente, EjecutorHerramientas
from erp_support_agent.llm import LlamadaTool


class AlmacenConfirmaciones:
    def __init__(self, ttl_s: float = 600, reloj: Callable[[], float] = time.monotonic) -> None:
        self._ttl = ttl_s
        self._reloj = reloj  # inyectable: en tests simulamos el paso del tiempo
        self._items: dict[str, tuple[AccionPendiente, float]] = {}

    def guardar(self, accion: AccionPendiente) -> AccionPendiente:
        self._limpiar_vencidas()
        # Id impredecible: nadie puede adivinar el id de una acción ajena
        guardada = accion.model_copy(update={"id": secrets.token_urlsafe(16)})
        self._items[guardada.id] = (guardada, self._reloj() + self._ttl)
        return guardada

    def tomar(self, accion_id: str) -> AccionPendiente | None:
        """Devuelve la acción y la BORRA: cada confirmación se usa una sola vez."""
        item = self._items.pop(accion_id, None)
        if item is None or self._reloj() > item[1]:
            return None
        return item[0]

    def _limpiar_vencidas(self) -> None:
        ahora = self._reloj()
        for k in [k for k, (_, vence) in self._items.items() if ahora > vence]:
            del self._items[k]


class ResultadoConfirmacion(BaseModel):
    estado: str          # "ejecutada" | "cancelada" | "fallida"
    mensaje: str
    resultado: dict | None = None


async def resolver(
    accion: AccionPendiente, confirmar: bool, ejecutor: EjecutorHerramientas
) -> ResultadoConfirmacion:
    if not confirmar:
        return ResultadoConfirmacion(estado="cancelada", mensaje="Acción cancelada. No se creó nada.")

    # Se vuelve a validar: defensa en profundidad (los args podrían haber cambiado el schema)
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
