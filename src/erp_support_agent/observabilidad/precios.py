"""Costo ESTIMADO de cada llamada, con precios de referencia del tier pago.

Aunque el proyecto usa el tier gratuito, estimamos cuánto costaría en producción:
es lo primero que pregunta un equipo antes de lanzar un sistema con LLMs.

Fuente: https://ai.google.dev/gemini-api/docs/pricing (consultado 2026-11-30).
gemini-3.5-flash: tomado de fuentes secundarias (la tabla oficial no cargó completa).
Los precios cambian: verificar antes de usar estos números para presupuestar.
"""

# USD por 1 millón de tokens: (entrada, salida). La salida incluye tokens de "pensamiento".
PRECIOS_USD_POR_MILLON: dict[str, tuple[float, float]] = {
    "gemini-3.5-flash": (1.50, 9.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-embedding-001": (0.15, 0.0),
}


def costo_usd(modelo: str | None, tokens_entrada: int, tokens_salida: int) -> float:
    """Costo estimado. Modelo desconocido → 0 (y la traza guarda el nombre para revisarlo)."""
    if modelo not in PRECIOS_USD_POR_MILLON:
        return 0.0
    precio_in, precio_out = PRECIOS_USD_POR_MILLON[modelo]
    return round((tokens_entrada * precio_in + tokens_salida * precio_out) / 1_000_000, 6)
