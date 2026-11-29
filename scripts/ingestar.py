"""Ingesta de los manuales en pgvector.

Uso:  uv run python scripts/ingestar.py
Es incremental: re-ejecutarlo sin cambios en los manuales no llama al proveedor.
"""

import asyncio
import sys
from pathlib import Path

import psycopg

from erp_support_agent.config import get_settings
from erp_support_agent.rag.chunking import leer_archivo
from erp_support_agent.rag.embeddings import crear_proveedor
from erp_support_agent.rag.ingesta import ingerir_documento

MANUALES = Path(__file__).resolve().parent.parent / "data" / "manuales"


async def main() -> None:
    settings = get_settings()
    if not settings.database_url:
        sys.exit("Falta DATABASE_URL en .env")
    proveedor = crear_proveedor(settings)
    print(f"Proveedor: {proveedor.modelo} ({proveedor.dimensiones} dimensiones)")

    async with await psycopg.AsyncConnection.connect(
        settings.database_url.get_secret_value(), autocommit=True
    ) as conn:
        for ruta in sorted(MANUALES.glob("*.md")):
            r = await ingerir_documento(conn, leer_archivo(ruta), proveedor)
            print(
                f"  {r.documento} v{r.version}: {r.chunks} chunks · "
                f"{r.embebidos} embebidos · {r.borrados} borrados"
            )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    # psycopg async en Windows necesita el event loop "Selector".
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
