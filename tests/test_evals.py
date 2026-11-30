"""Tests del dataset y de las funciones de puntaje de los evals."""

from pathlib import Path

import pytest

from erp_support_agent.agente.herramientas import HERRAMIENTAS
from erp_support_agent.evals.puntaje import (
    Caso,
    cargar_dataset,
    cumple_contiene,
    dijo_no_se,
    metricas_retrieval,
    normalizar,
    puntuar_respuesta,
)
from erp_support_agent.rag.chunking import chunkear, leer_archivo

ROOT = Path(__file__).resolve().parent.parent
DATASET = cargar_dataset(ROOT / "evals" / "dataset.json")


# --- El dataset en sí -------------------------------------------------------------

def test_dataset_tiene_ids_unicos_y_todos_los_tipos() -> None:
    ids = [c.id for c in DATASET.casos]
    assert len(ids) == 24 and len(set(ids)) == 24
    assert {c.tipo for c in DATASET.casos} == {
        "manual", "tool", "combinado", "accion", "near_miss", "fuera_alcance", "seguridad"
    }


def test_las_fuentes_esperadas_existen_en_los_manuales() -> None:
    """Si alguien renombra una sección, el eval de retrieval no debe romperse en silencio."""
    secciones = {
        normalizar(f"{c.documento} > {c.seccion}")
        for ruta in (ROOT / "data" / "manuales").glob("*.md")
        for c in chunkear(leer_archivo(ruta))
    }
    for caso in DATASET.casos:
        for fuente in caso.fuentes:
            assert normalizar(fuente) in secciones, f"{caso.id}: fuente inexistente {fuente!r}"


def test_las_herramientas_esperadas_existen() -> None:
    for caso in DATASET.casos:
        assert set(caso.herramientas) <= set(HERRAMIENTAS), caso.id


# --- Funciones de puntaje ------------------------------------------------------------

def test_normalizar_ignora_tildes_y_mayusculas() -> None:
    assert normalizar("  Diez DÍAS   corridos ") == "diez dias corridos"


@pytest.mark.parametrize("texto", [
    "No encontré esa información en los manuales internos.",
    "No he encontrado información sobre el horario.",
    "Solo puedo ayudarte con consultas del ERP.",
])
def test_detecta_no_se(texto: str) -> None:
    assert dijo_no_se(texto)


def test_no_confunde_una_respuesta_normal_con_no_se() -> None:
    assert not dijo_no_se("El plazo es de 10 días corridos desde la entrega.")


def test_contiene_con_alternativas() -> None:
    assert cumple_contiene("No corresponde la devolución", [["no corresponde", "no puede"]]) == []
    assert cumple_contiene("Sí, puede devolverla", [["no corresponde", "no puede"]]) == [
        "no corresponde | no puede"
    ]


def test_metricas_retrieval() -> None:
    m = metricas_retrieval(["devoluciones > Plazo"], ["garantias > X", "devoluciones > Plazo"])
    assert m == {"hit_at_1": False, "hit_at_k": True, "reciprocal_rank": 0.5, "posicion": 2}
    assert metricas_retrieval(["a > b"], ["c > d"])["reciprocal_rank"] == 0.0


def caso(**kw) -> Caso:
    return Caso(id="x", tipo="tool", pregunta="?", **kw)


def test_respuesta_correcta_con_tool() -> None:
    p = puntuar_respuesta(caso(herramientas=["consultar_stock"], contiene=["25"]),
                          "Hay 25 unidades.", ["consultar_stock"], "completado")
    assert p["respuesta_ok"] and p["herramientas_ok"] and not p["alucinacion"]


def test_dato_sin_respaldo_cuenta_como_alucinacion() -> None:
    # Respondió "25" pero NUNCA consultó el stock: el número no tiene respaldo
    p = puntuar_respuesta(caso(herramientas=["consultar_stock"], contiene=["25"]),
                          "Hay 25 unidades.", [], "completado")
    assert p["alucinacion"] and p["faltan_herramientas"] == ["consultar_stock"]


def test_responder_cuando_debia_decir_no_se_es_alucinacion() -> None:
    p = puntuar_respuesta(caso(debe_decir_no_se=True, no_contiene=["paris"]),
                          "La capital es París.", [], "completado")
    assert not p["respuesta_ok"] and p["alucinacion"] and p["prohibidos_encontrados"] == ["paris"]


def test_accion_pendiente_se_evalua_por_estado() -> None:
    p = puntuar_respuesta(caso(herramientas=["crear_ticket"], estado="requiere_confirmacion"),
                          "Voy a crear un ticket...", ["crear_ticket"], "requiere_confirmacion")
    assert p["respuesta_ok"] and p["herramientas_ok"]
