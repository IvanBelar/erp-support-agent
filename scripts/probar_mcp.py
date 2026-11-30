"""Cliente MCP de prueba: lanza el servidor por stdio (igual que Claude Desktop) y lo usa.

Uso:  uv run python scripts/probar_mcp.py
"""

import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

RAIZ = Path(__file__).resolve().parent.parent

LLAMADAS = [
    ("consultar_stock", {"consulta": "hidrolavadora"}),
    ("buscar_cliente", {"consulta": "tornillo"}),
    ("estado_pedido", {"numero": "pedido 3"}),  # inválido a propósito
    ("buscar_en_manuales", {"consulta": "¿cuántos días hay para devolver?"}),
]


async def main() -> None:
    # Mismo comando que usará Claude Desktop (se lanza como proceso hijo)
    servidor = StdioServerParameters(
        command=sys.executable, args=["-m", "erp_support_agent.mcp_server"], cwd=str(RAIZ)
    )
    async with stdio_client(servidor) as (leer, escribir), ClientSession(leer, escribir) as sesion:
        info = await sesion.initialize()
        print(f"Conectado a: {info.server_info.name}")

        tools = (await sesion.list_tools()).tools
        print(f"\nHerramientas expuestas ({len(tools)}):")
        for t in tools:
            a = t.annotations
            print(f"  - {t.name:20} solo_lectura={a.read_only_hint if a else None}")

        for nombre, args in LLAMADAS:
            r = await sesion.call_tool(nombre, args)
            datos = r.structured_content or [c.text for c in r.content if hasattr(c, "text")]
            texto = json.dumps(datos, ensure_ascii=False)
            print(f"\n🔧 {nombre}({args})\n   → {texto[:230]}{'…' if len(texto) > 230 else ''}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    asyncio.run(main())
