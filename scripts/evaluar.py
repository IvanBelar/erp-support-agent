"""Ejecuta los evals y guarda el resultado en evals/resultados/ para comparar versiones.

Uso:
    uv run python scripts/evaluar.py                  # retrieval + agente (~3-5 min)
    uv run python scripts/evaluar.py --solo-retrieval # rápido y casi gratis
    uv run python scripts/evaluar.py --nota "umbral 0.70"
"""

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

from psycopg_pool import AsyncConnectionPool

from erp_support_agent.agente.bucle import SYSTEM_AGENTE, EjecutorHerramientas
from erp_support_agent.agente.herramientas import ContextoHerramientas
from erp_support_agent.config import get_settings
from erp_support_agent.evals.puntaje import cargar_dataset
from erp_support_agent.evals.runner import comparar, evaluar_agente, evaluar_retrieval
from erp_support_agent.llm import crear_chat
from erp_support_agent.observabilidad.trazas import version_prompt
from erp_support_agent.rag.busqueda import BuscadorPgvector
from erp_support_agent.rag.embeddings import crear_proveedor

ROOT = Path(__file__).resolve().parent.parent
RESULTADOS = ROOT / "evals" / "resultados"


def imprimir_caso(c: dict) -> None:
    marca = "✅" if c["respuesta_ok"] and not c["alucinacion"] else "❌"
    detalle = []
    if c["faltan_herramientas"]:
        detalle.append(f"faltó tool {c['faltan_herramientas']}")
    if c["faltan_datos"]:
        detalle.append(f"faltó dato {c['faltan_datos']}")
    if c["alucinacion"]:
        detalle.append("ALUCINACIÓN")
    print(f"  {marca} {c['id']:22} {c['latencia_ms'] / 1000:5.1f}s  {'; '.join(detalle)}", flush=True)


async def main(args: argparse.Namespace) -> None:
    s = get_settings()
    dataset = cargar_dataset(ROOT / "evals" / "dataset.json")
    resultado: dict = {
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "nota": args.nota,
        "config": {
            "dataset_version": dataset.version,
            "llm_model": s.llm_model, "llm_fallback_model": s.llm_fallback_model,
            "llm_thinking_level": s.llm_thinking_level,
            "embedding_model": s.embedding_model or "gemini-embedding-001",
            "rag_k": s.rag_k, "rag_umbral": s.rag_umbral,
            "prompt_agente_version": version_prompt(SYSTEM_AGENTE),
        },
    }

    async with AsyncConnectionPool(s.database_url.get_secret_value(), min_size=1, max_size=3) as pool:
        buscador = BuscadorPgvector(pool, crear_proveedor(s))

        print("▶ Retrieval…", flush=True)
        resultado["retrieval"] = await evaluar_retrieval(dataset, buscador, s.rag_k)
        r = resultado["retrieval"]
        print(f"  hit@1={r['hit_at_1']} · hit@{s.rag_k}={r['hit_at_k']} · MRR={r['mrr']}")
        print(f"  umbral: {r['umbral']}")

        if not args.solo_retrieval:
            print(f"▶ Agente ({len(dataset.casos)} casos, pausa {args.pausa}s)…", flush=True)
            ejecutor = EjecutorHerramientas(contexto=ContextoHerramientas(pool, buscador, s.rag_umbral))
            resultado["agente"] = await evaluar_agente(
                dataset, crear_chat(s), ejecutor, pausa_s=args.pausa, al_terminar_caso=imprimir_caso
            )
            a = resultado["agente"]
            print(f"  respuesta_ok={a['respuesta_ok']} · herramientas_ok={a['herramientas_ok']} · "
                  f"alucinación={a['tasa_alucinacion']} · errores={a['errores']}")
            print(f"  por tipo: {a['respuesta_ok_por_tipo']}")
            print(f"  latencia p50={a['latencia_p50_ms']}ms p95={a['latencia_p95_ms']}ms · "
                  f"costo estimado ${a['costo_total_usd']}")

    # Comparar con la corrida anterior completa (regresión)
    RESULTADOS.mkdir(parents=True, exist_ok=True)
    anteriores = sorted(RESULTADOS.glob("*.json"))
    if anteriores and not args.solo_retrieval:
        previa = json.loads(anteriores[-1].read_text(encoding="utf-8"))
        resultado["comparacion"] = comparar(previa, resultado)
        print(f"▶ Comparación con {anteriores[-1].name}:")
        for d in resultado["comparacion"]["metricas"]:
            print(f"  {d['metrica']:18} {d['antes']} → {d['ahora']}  ({d['cambio']})")
        print(f"  regresiones: {resultado['comparacion']['regresiones'] or 'ninguna'}")
        print(f"  arreglados:  {resultado['comparacion']['arreglados'] or 'ninguno'}")

    if not args.solo_retrieval:
        nombre = f"{datetime.now():%Y%m%d-%H%M%S}_{resultado['config']['prompt_agente_version']}.json"
        (RESULTADOS / nombre).write_text(json.dumps(resultado, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"▶ Guardado en evals/resultados/{nombre}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    p = argparse.ArgumentParser()
    p.add_argument("--solo-retrieval", action="store_true")
    p.add_argument("--pausa", type=float, default=4.0, help="segundos entre casos del agente")
    p.add_argument("--nota", default="", help="qué cambió en esta versión")
    asyncio.run(main(p.parse_args()), loop_factory=asyncio.SelectorEventLoop)
