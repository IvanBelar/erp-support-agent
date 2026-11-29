"""Diagnóstico del .env: dice qué está configurado y si las conexiones funcionan.

NUNCA imprime valores secretos: solo sí/no, versiones y mensajes de error saneados.
Uso:  uv run python scripts/check_env.py
"""

import asyncio
import re
import sys

import httpx
import psycopg

from erp_support_agent.config import get_settings

OK, FAIL, SKIP = "✅", "❌", "⏭️ "


def sanear(texto: str) -> str:
    """Borra cualquier cosa con forma de contraseña en una URL (usuario:CLAVE@host)."""
    return re.sub(r"(://[^:/@\s]+:)[^@\s]+@", r"\1****@", texto)


async def check_database(url: str) -> None:
    if "[YOUR-PASSWORD]" in url:
        print(f"{FAIL} DATABASE_URL todavía tiene el texto [YOUR-PASSWORD] sin reemplazar")
        return
    try:
        async with await psycopg.AsyncConnection.connect(url, connect_timeout=10) as conn:
            cur = await conn.execute("select current_setting('server_version')")
            (version,) = await cur.fetchone()  # type: ignore[misc]
            print(f"{OK} Postgres conectado (versión {version})")

            cur = await conn.execute("select count(*) from productos")
            (n,) = await cur.fetchone()  # type: ignore[misc]
            print(f"{OK} Tabla productos visible: {n} filas (esperado: 15)")

            cur = await conn.execute(
                "select installed_version from pg_available_extensions where name = 'vector'"
            )
            row = await cur.fetchone()
            estado = "instalada" if row and row[0] else "disponible, aún no activada"
            print(f"{OK} Extensión pgvector: {estado}")
    except Exception as exc:  # mostramos el tipo y un mensaje sin secretos
        print(f"{FAIL} Postgres: {type(exc).__name__}: {sanear(str(exc))[:300]}")


async def check_gemini(key: str) -> None:
    # Listar modelos es gratis y valida la clave. La clave va en un header, no en la URL.
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                headers={"x-goog-api-key": key},
            )
        if r.status_code == 200:
            modelos = [m["name"] for m in r.json().get("models", []) if "embed" in m["name"]]
            print(f"{OK} Gemini API key válida. Modelos de embeddings: {', '.join(modelos)}")
        else:
            print(f"{FAIL} Gemini respondió HTTP {r.status_code} (¿clave mal copiada?)")
    except httpx.HTTPError as exc:
        print(f"{FAIL} Gemini: {type(exc).__name__}")


async def main() -> None:
    s = get_settings()
    print("--- Variables cargadas (solo sí/no) ---")
    for nombre in ("database_url", "gemini_api_key", "anthropic_api_key"):
        valor = getattr(s, nombre)
        cargada = valor is not None and valor.get_secret_value().strip() != ""
        print(f"{OK if cargada else SKIP} {nombre.upper()}: {'cargada' if cargada else 'vacía'}")

    print("--- Conexiones ---")
    if s.database_url and s.database_url.get_secret_value().strip():
        await check_database(s.database_url.get_secret_value())
    if s.gemini_api_key and s.gemini_api_key.get_secret_value().strip():
        await check_gemini(s.gemini_api_key.get_secret_value())


if __name__ == "__main__":
    # La consola de Windows puede usar cp1252 (sin emojis); forzamos UTF-8.
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    # En Windows, psycopg async necesita el event loop "Selector" (no el Proactor por defecto).
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
