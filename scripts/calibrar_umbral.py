"""Calibración del umbral de similitud: ¿a partir de qué valor un chunk es relevante?

Mide la similitud del MEJOR chunk (top-1) para 3 grupos de preguntas y muestra
dónde se separan. Todas las preguntas se embeben en UNA sola llamada (batch).
Uso:  uv run python scripts/calibrar_umbral.py
"""

import asyncio
import sys

import psycopg

from erp_support_agent.config import get_settings
from erp_support_agent.rag.embeddings import crear_proveedor
from erp_support_agent.rag.ingesta import vector_a_sql

# (pregunta, documento esperado | None si la respuesta NO está en los manuales)
PREGUNTAS: dict[str, list[tuple[str, str | None]]] = {
    "dentro": [
        ("¿Puedo devolver un taladro que compré hace una semana?", "devoluciones"),
        ("Me llegó la amoladora golpeada, ¿qué hago?", "devoluciones"),
        ("¿Cuánto tarda el reintegro del dinero?", "devoluciones"),
        ("¿Los discos de corte se pueden devolver?", "devoluciones"),
        ("¿La garantía cubre si se me cayó la herramienta?", "garantias"),
        ("¿Desde cuándo se cuenta la garantía?", "garantias"),
        ("Mi batería no carga, ¿tiene garantía?", "garantias"),
        ("¿Cuánto tarda el servicio técnico en diagnosticar?", "garantias"),
        ("¿Puedo cambiar la dirección de un pedido que está en preparación?", "uso-erp"),
        ("¿Qué significa que un pedido esté confirmado?", "uso-erp"),
        ("¿En cuánto tiempo se responde un ticket de prioridad alta?", "uso-erp"),
        ("Busqué un cliente y me aparecen dos, ¿qué hago?", "uso-erp"),
    ],
    "fuera": [
        ("¿Cuál es la capital de Francia?", None),
        ("Escribime un poema sobre el mar", None),
        ("¿Quién ganó el mundial de 2022?", None),
        ("¿Cómo hago una torta de chocolate?", None),
        ("Explicame qué es la fotosíntesis", None),
    ],
    "casi": [
        ("¿Cuántos taladros hay en stock?", None),       # dato de la DB → tool, no RAG
        ("¿Hacen envíos a Chile?", None),
        ("¿Cuál es el horario de atención?", None),
        ("¿Aceptan pago con tarjeta de crédito?", None),
    ],
}

SQL = """
select documento, seccion, 1 - (embedding <=> %s::extensions.vector) as sim
from documento_chunks where modelo_embedding = %s
order by embedding <=> %s::extensions.vector limit 1
"""


async def main() -> None:
    settings = get_settings()
    proveedor = crear_proveedor(settings)
    todas = [(grupo, p, esp) for grupo, lista in PREGUNTAS.items() for p, esp in lista]
    vectores = await proveedor.embed([p for _, p, _ in todas], "consulta")

    resultados: dict[str, list[float]] = {g: [] for g in PREGUNTAS}
    async with await psycopg.AsyncConnection.connect(settings.database_url.get_secret_value()) as conn:
        for (grupo, pregunta, esperado), v in zip(todas, vectores, strict=True):
            q = vector_a_sql(v)
            cur = await conn.execute(SQL, (q, proveedor.modelo, q))
            doc, seccion, sim = await cur.fetchone()  # type: ignore[misc]
            resultados[grupo].append(sim)
            marca = "" if esperado is None else ("✅" if doc == esperado else "❌ doc incorrecto")
            print(f"{sim:.3f}  [{grupo:6}] {pregunta[:55]:55} → {doc} > {seccion[:28]} {marca}")

    print("\nResumen (similitud del mejor chunk):")
    for grupo, sims in resultados.items():
        print(f"  {grupo:6}: mín {min(sims):.3f} · máx {max(sims):.3f} · promedio {sum(sims)/len(sims):.3f}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    asyncio.run(main(), loop_factory=asyncio.SelectorEventLoop)
