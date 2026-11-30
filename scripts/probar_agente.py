"""Prueba el agente con preguntas reales (Gemini + Supabase) y muestra cada paso.

Uso:
    uv run python scripts/probar_agente.py                     # preguntas de ejemplo
    uv run python scripts/probar_agente.py "¿hay taladros?"   # tu pregunta
"""

import asyncio
import json
import sys

from psycopg_pool import AsyncConnectionPool

from erp_support_agent.agente.bucle import EjecutorHerramientas, ejecutar_agente
from erp_support_agent.agente.herramientas import ContextoHerramientas
from erp_support_agent.config import get_settings
from erp_support_agent.llm import crear_chat
from erp_support_agent.rag.busqueda import BuscadorPgvector
from erp_support_agent.rag.embeddings import crear_proveedor

EJEMPLOS = [
    "¿Hay stock de la amoladora de 230 mm?",
    "¿Tienen hidrolavadoras?",
    "¿Cómo va el pedido PED-2026-0003 y de qué cliente es?",
    "Necesito los datos del cliente Tornillo",
    "Crea un ticket de envío para CLI-0004 porque el pedido PED-2026-0003 no llega",
]


async def main(preguntas: list[str]) -> None:
    s = get_settings()
    async with AsyncConnectionPool(s.database_url.get_secret_value(), min_size=1, max_size=2) as pool:
        buscador = BuscadorPgvector(pool, crear_proveedor(s))
        llm = crear_chat(s)
        ejecutor = EjecutorHerramientas(contexto=ContextoHerramientas(pool, buscador, s.rag_umbral))
        for pregunta in preguntas:
            r = await ejecutar_agente(pregunta, llm, ejecutor)
            print(f"\n❓ {pregunta}")
            for p in r.pasos:
                if p.tipo == "tool":
                    detalle = p.error or json.dumps(p.resultado, ensure_ascii=False)[:160]
                    print(f"   🔧 {p.nombre}({json.dumps(p.args, ensure_ascii=False)}) → {detalle}")
            print(f"💬 {r.respuesta}")
            if r.accion_pendiente:
                print(f"⏸️  PENDIENTE DE CONFIRMACIÓN: {r.accion_pendiente.model_dump_json()}")
            ms = sum(p.ms for p in r.pasos)
            print(f"⚙️  estado={r.estado} · vueltas LLM={sum(p.tipo == 'llm' for p in r.pasos)} "
                  f"· tokens={r.tokens_entrada}/{r.tokens_salida} · {ms / 1000:.1f}s")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    asyncio.run(main(sys.argv[1:] or EJEMPLOS), loop_factory=asyncio.SelectorEventLoop)
