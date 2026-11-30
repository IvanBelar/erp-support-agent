"""Utilidades HTTP compartidas por todos los proveedores de IA (embeddings y chat)."""

import asyncio
import random

import httpx

# Errores transitorios: vale la pena reintentar (límite de velocidad o falla del servidor)
REINTENTABLES = {429, 500, 502, 503, 504}


class ProveedorError(RuntimeError):
    """Falla de un proveedor de IA (sin datos sensibles en el mensaje)."""


async def post_con_reintentos(
    client: httpx.AsyncClient,
    url: str,
    *,
    headers: dict[str, str],
    json: dict,
    intentos: int = 4,
    espera_base: float = 1.0,
    error: type[ProveedorError] = ProveedorError,
) -> dict:
    """POST con reintentos y backoff exponencial (1s, 2s, 4s... + jitter).

    Jitter = un poco de azar en la espera, para que muchos clientes que fallaron
    a la vez no reintenten todos en el mismo instante.
    """
    for intento in range(intentos):
        try:
            r = await client.post(url, headers=headers, json=json)
        except httpx.TransportError as exc:  # timeout, conexión cortada, DNS...
            if intento == intentos - 1:
                raise error(f"error de red: {type(exc).__name__}") from exc
        else:
            if r.status_code == 200:
                return r.json()
            if r.status_code not in REINTENTABLES or intento == intentos - 1:
                # No incluimos headers ni body del request: ahí está la API key.
                raise error(f"HTTP {r.status_code}: {r.text[:300]}")
        await asyncio.sleep(espera_base * 2**intento + random.uniform(0, 0.5))
    raise AssertionError("inalcanzable")
