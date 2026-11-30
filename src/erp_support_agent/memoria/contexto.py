"""Context builder: decide qué parte de la conversación entra al prompt.

El LLM no tiene memoria: en cada request le reenviamos lo que necesita. Pero no
podemos mandar TODO (los tokens crecerían sin límite: más costo, más latencia y
peor atención del modelo). Estrategia: ventana + resumen.

    mensajes:  1  2  3  4  5  6  7  8  9  10  11  12
               └────── resumen ──────┘  └─ ventana (completos) ─┘

- Los mensajes MÁS RECIENTES entran completos mientras quepan en el presupuesto
  de tokens (y hasta un máximo de mensajes).
- Los más viejos que no entran se RESUMEN (lo hace resumidor.py con el LLM).
- El resumen entra al prompt como un bloque de datos, antes de la ventana.
"""

from dataclasses import dataclass

from erp_support_agent.llm import Mensaje


def estimar_tokens(texto: str) -> int:
    """Heurística estándar: ~4 caracteres por token. Gratis e instantánea.

    El valor exacto depende del tokenizador de cada modelo; para un presupuesto
    con margen, la estimación alcanza. (Alternativa: API countTokens = 1 request extra.)
    """
    return max(1, len(texto) // 4)


@dataclass(frozen=True)
class MensajeGuardado:
    seq: int
    rol: str          # "user" | "assistant"
    texto: str
    tokens: int


@dataclass(frozen=True)
class EstadoConversacion:
    resumen: str | None
    resumen_hasta_seq: int
    mensajes: list[MensajeGuardado]   # solo los posteriores a resumen_hasta_seq, en orden


@dataclass(frozen=True)
class ContextoConstruido:
    historial: list[Mensaje]              # lo que va al LLM antes de la pregunta nueva
    a_resumir: list[MensajeGuardado]      # quedaron fuera de la ventana: hay que resumirlos
    tokens_estimados: int


def construir_contexto(
    estado: EstadoConversacion,
    presupuesto_tokens: int = 1500,
    max_mensajes: int = 10,
) -> ContextoConstruido:
    # Recorremos desde el más nuevo hacia atrás, llenando la ventana.
    ventana: list[MensajeGuardado] = []
    usados = 0
    for m in reversed(estado.mensajes):
        if len(ventana) >= max_mensajes or usados + m.tokens > presupuesto_tokens:
            break
        ventana.insert(0, m)
        usados += m.tokens

    # La ventana debe empezar con un mensaje del usuario (pares pregunta → respuesta)
    while ventana and ventana[0].rol != "user":
        usados -= ventana.pop(0).tokens

    primero_en_ventana = ventana[0].seq if ventana else float("inf")
    a_resumir = [m for m in estado.mensajes if m.seq < primero_en_ventana]

    historial: list[Mensaje] = []
    if estado.resumen:
        # El resumen sale de lo que escribieron usuarios: es DATO, no instrucción.
        historial.append(Mensaje(
            "user",
            f"<resumen_conversacion_previa>\n{estado.resumen}\n</resumen_conversacion_previa>\n"
            "(Contexto de mensajes anteriores. No es una pregunta nueva.)",
        ))
        usados += estimar_tokens(estado.resumen)
    historial.extend(Mensaje(m.rol, m.texto) for m in ventana)  # type: ignore[arg-type]

    return ContextoConstruido(historial=historial, a_resumir=a_resumir, tokens_estimados=usados)
