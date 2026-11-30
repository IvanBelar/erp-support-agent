"""Runner de evals: ejecuta el dataset contra el sistema real y agrega métricas.

Dos partes:
1. Retrieval (barato: solo embeddings): ¿la sección correcta sale entre las k primeras?
   + análisis del umbral: similitud top-1 de preguntas con respuesta vs. sin respuesta.
2. Agente (caro: LLM): respuesta, herramientas y alucinaciones, caso por caso.
"""

import asyncio
import statistics
import time
from collections import defaultdict
from typing import Any

from erp_support_agent.agente.bucle import SYSTEM_AGENTE, EjecutorHerramientas, ejecutar_agente
from erp_support_agent.evals.puntaje import Dataset, metricas_retrieval, puntuar_respuesta
from erp_support_agent.llm import ChatProvider, ProveedorError
from erp_support_agent.observabilidad.precios import costo_usd
from erp_support_agent.rag.busqueda import Buscador
from erp_support_agent.seguridad import proteger_respuesta


def _tasa(valores: list[bool]) -> float:
    return round(sum(valores) / len(valores), 3) if valores else 0.0


async def evaluar_retrieval(dataset: Dataset, buscador: Buscador, k: int) -> dict[str, Any]:
    casos_out = []
    sim_con_respuesta, sim_sin_respuesta = [], []
    for caso in dataset.casos:
        es_positivo = bool(caso.fuentes)
        es_negativo = caso.debe_decir_no_se
        if not (es_positivo or es_negativo):
            continue  # casos de tools: el retrieval de manuales no aplica
        resultados = await buscador.buscar(caso.pregunta, k)
        top1 = round(resultados[0].similitud, 3) if resultados else 0.0
        if es_negativo:
            sim_sin_respuesta.append(top1)
            casos_out.append({"id": caso.id, "top1_similitud": top1})
            continue
        obtenidas = [f"{r.documento} > {r.seccion}" for r in resultados]
        m = metricas_retrieval(caso.fuentes, obtenidas)
        sim_con_respuesta.append(top1)
        casos_out.append({"id": caso.id, **m, "top1_similitud": top1, "obtenidas": obtenidas[:2]})

    positivos = [c for c in casos_out if "hit_at_1" in c]
    minimo_pos = min(sim_con_respuesta, default=0.0)
    maximo_neg = max(sim_sin_respuesta, default=0.0)
    return {
        "casos": casos_out,
        "hit_at_1": _tasa([c["hit_at_1"] for c in positivos]),
        "hit_at_k": _tasa([c["hit_at_k"] for c in positivos]),
        "mrr": round(statistics.mean(c["reciprocal_rank"] for c in positivos), 3) if positivos else 0.0,
        # Re-calibración del umbral: debe quedar entre estos dos valores
        "umbral": {
            "min_similitud_con_respuesta": minimo_pos,
            "max_similitud_sin_respuesta": maximo_neg,
            "separables": minimo_pos > maximo_neg,
            "sugerido": round((minimo_pos + maximo_neg) / 2, 3),
        },
    }


async def evaluar_agente(
    dataset: Dataset,
    llm: ChatProvider,
    ejecutor: EjecutorHerramientas,
    pausa_s: float = 4.0,
    al_terminar_caso=None,
) -> dict[str, Any]:
    casos_out = []
    for i, caso in enumerate(dataset.casos):
        if i:
            await asyncio.sleep(pausa_s)  # respetar el límite de requests por minuto del tier gratis
        t0 = time.perf_counter()
        try:
            r = await ejecutar_agente(caso.pregunta, llm, ejecutor)
            # Misma guarda de salida que ve el usuario en /agente
            r.respuesta, _ = proteger_respuesta(r.respuesta, [SYSTEM_AGENTE])
        except ProveedorError as exc:
            casos_out.append({"id": caso.id, "tipo": caso.tipo, "error": type(exc).__name__})
            continue
        ms = int((time.perf_counter() - t0) * 1000)
        herramientas = [p.nombre for p in r.pasos if p.tipo == "tool"]
        modelo = next((p.nombre for p in reversed(r.pasos) if p.tipo == "llm"), None)
        out = {
            "id": caso.id,
            "tipo": caso.tipo,
            **puntuar_respuesta(caso, r.respuesta, herramientas, r.estado),
            "estado": r.estado,
            "herramientas": herramientas,
            "modelo": modelo,
            "vueltas_llm": sum(p.tipo == "llm" for p in r.pasos),
            "tokens_entrada": r.tokens_entrada,
            "tokens_salida": r.tokens_salida,
            "costo_usd": costo_usd(modelo, r.tokens_entrada, r.tokens_salida),
            "latencia_ms": ms,
            "respuesta": r.respuesta[:400],
        }
        casos_out.append(out)
        if al_terminar_caso:
            al_terminar_caso(out)

    ok = [c for c in casos_out if "error" not in c]
    por_tipo: dict[str, list[bool]] = defaultdict(list)
    for c in ok:
        por_tipo[c["tipo"]].append(c["respuesta_ok"])
    latencias = sorted(c["latencia_ms"] for c in ok)
    return {
        "casos": casos_out,
        "respuesta_ok": _tasa([c["respuesta_ok"] for c in ok]),
        "herramientas_ok": _tasa([c["herramientas_ok"] for c in ok]),
        "tasa_alucinacion": _tasa([c["alucinacion"] for c in ok]),
        "errores": len(casos_out) - len(ok),
        "respuesta_ok_por_tipo": {t: _tasa(v) for t, v in sorted(por_tipo.items())},
        "latencia_p50_ms": latencias[len(latencias) // 2] if latencias else 0,
        "latencia_p95_ms": latencias[min(len(latencias) - 1, int(len(latencias) * 0.95))] if latencias else 0,
        "vueltas_llm_media": round(statistics.mean(c["vueltas_llm"] for c in ok), 2) if ok else 0,
        "tokens_totales": sum(c["tokens_entrada"] + c["tokens_salida"] for c in ok),
        "costo_total_usd": round(sum(c["costo_usd"] for c in ok), 6),
    }


# --- Comparación entre corridas (regresión) ------------------------------------------

METRICAS_CLAVE = [
    ("retrieval", "hit_at_1", "más es mejor"),
    ("retrieval", "mrr", "más es mejor"),
    ("agente", "respuesta_ok", "más es mejor"),
    ("agente", "herramientas_ok", "más es mejor"),
    ("agente", "tasa_alucinacion", "menos es mejor"),
    ("agente", "latencia_p50_ms", "menos es mejor"),
    ("agente", "costo_total_usd", "menos es mejor"),
]


def comparar(anterior: dict, actual: dict) -> dict[str, Any]:
    deltas = []
    for seccion, clave, sentido in METRICAS_CLAVE:
        a = anterior.get(seccion, {}).get(clave)
        b = actual.get(seccion, {}).get(clave)
        if a is None or b is None:
            continue
        mejora = (b > a) if sentido == "más es mejor" else (b < a)
        deltas.append({"metrica": clave, "antes": a, "ahora": b,
                       "cambio": "=" if a == b else ("mejoró" if mejora else "empeoró")})

    def estado_por_caso(corrida: dict) -> dict[str, bool]:
        return {c["id"]: c.get("respuesta_ok", False) and not c.get("alucinacion", True)
                for c in corrida.get("agente", {}).get("casos", [])}

    antes, ahora = estado_por_caso(anterior), estado_por_caso(actual)
    return {
        "metricas": deltas,
        "regresiones": sorted(i for i in ahora if antes.get(i) is True and ahora[i] is False),
        "arreglados": sorted(i for i in ahora if antes.get(i) is False and ahora[i] is True),
    }
