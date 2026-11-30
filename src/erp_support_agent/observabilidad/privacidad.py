"""Privacidad en logs: enmascarar datos sensibles antes de guardar una traza.

Un log es una COPIA de los datos que suele tener menos protección que la base
principal (más gente lo lee, se exporta, se guarda más tiempo). Regla: no guardar
en logs lo que no hace falta para depurar.
"""

import json
import re
from typing import Any

_PATRONES: list[tuple[re.Pattern[str], str]] = [
    # Claves de API: Google (AIza...), OpenAI/Anthropic (sk-...), tokens largos
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), "[SECRETO]"),
    (re.compile(r"\bsk-[0-9A-Za-z_\-]{16,}"), "[SECRETO]"),
    (re.compile(r"postgres(?:ql)?://\S+"), "[URL_DB]"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"\b\d{2}-\d{8}-\d\b"), "[CUIT]"),
    # Solo con prefijo internacional: sin el "+", fechas como 2026-11-30 parecerían teléfonos
    (re.compile(r"\+\d[\d\s-]{8,}\d"), "[TELEFONO]"),
]


def enmascarar(texto: str | None, max_chars: int = 500) -> str | None:
    if texto is None:
        return None
    for patron, reemplazo in _PATRONES:
        texto = patron.sub(reemplazo, texto)
    return texto if len(texto) <= max_chars else texto[:max_chars] + "…"


def recortar(valor: Any, max_chars: int = 300) -> Any:
    """Versión corta y enmascarada de un dict/list para guardar en la traza."""
    texto = json.dumps(valor, ensure_ascii=False, default=str)
    texto = enmascarar(texto, max_chars) or ""
    return texto
