"""Tests de observabilidad: costos, privacidad y construcción de trazas (sin red ni DB)."""

from erp_support_agent.agente.bucle import PasoTraza, ResultadoAgente
from erp_support_agent.observabilidad.precios import costo_usd
from erp_support_agent.observabilidad.privacidad import enmascarar, recortar
from erp_support_agent.observabilidad.trazas import traza_de_agente, traza_de_error, version_prompt


def test_costo_usd_por_millon_de_tokens() -> None:
    # 1M de entrada a $1.50 + 1M de salida a $9.00
    assert costo_usd("gemini-3.5-flash", 1_000_000, 1_000_000) == 10.5
    assert costo_usd("gemini-3.5-flash", 2000, 300) == 0.0057
    assert costo_usd("modelo-desconocido", 1000, 1000) == 0.0
    assert costo_usd(None, 0, 0) == 0.0


def test_enmascarar_datos_sensibles() -> None:
    texto = ("Mi mail es juan@empresa.com, CUIT 30-71234567-1, tel +54 351 555-0101, "
             "key AIzaSyA1234567890abcdefghijk y postgresql://u:clave@host/db")
    r = enmascarar(texto)
    for sensible in ("juan@empresa.com", "30-71234567-1", "555-0101", "AIzaSy", "clave@host"):
        assert sensible not in r
    assert "[EMAIL]" in r and "[CUIT]" in r and "[TELEFONO]" in r and "[SECRETO]" in r


def test_enmascarar_no_rompe_datos_de_negocio() -> None:
    texto = "Pedido PED-2026-0003 del 2026-11-18, cliente CLI-0004, SKU AMO-KRO-230"
    assert enmascarar(texto) == texto


def test_enmascarar_recorta_textos_largos() -> None:
    assert enmascarar("x" * 600, max_chars=500).endswith("…")
    assert len(recortar({"a": "y" * 1000}, max_chars=50)) <= 51


def test_version_prompt_cambia_si_cambia_el_prompt() -> None:
    assert version_prompt("reglas v1") == version_prompt("reglas v1")
    assert version_prompt("reglas v1") != version_prompt("reglas v2")
    assert len(version_prompt("x")) == 12


def test_traza_de_agente_detecta_fallback_tools_y_fuentes() -> None:
    r = ResultadoAgente(
        respuesta="No corresponde.", estado="completado", tokens_entrada=3000, tokens_salida=250,
        pasos=[
            PasoTraza(paso=1, tipo="llm", nombre="gemini-3.5-flash-lite", ms=900),  # fallback
            PasoTraza(paso=1, tipo="tool", nombre="buscar_en_manuales", ms=300,
                      args={"consulta": "plazo"},
                      resultado={"encontrado": True, "fragmentos": [
                          {"fuente": "Devoluciones v1.2 > Plazo", "contenido": "...", "similitud": 0.73}]}),
            PasoTraza(paso=2, tipo="llm", nombre="gemini-3.5-flash-lite", ms=800),
        ],
    )
    t = traza_de_agente("¿mail juan@x.com?", r, 2100, "gemini-3.5-flash", "prompt")

    assert t.estado == "ok" and t.uso_fallback is True and t.llamadas_llm == 2
    assert t.herramientas == ["buscar_en_manuales"]
    assert t.fuentes == [{"fuente": "Devoluciones v1.2 > Plazo", "similitud": 0.73}]
    assert "juan@x.com" not in t.pregunta
    assert t.costo_usd == costo_usd("gemini-3.5-flash-lite", 3000, 250)


def test_traza_de_error_guarda_solo_el_tipo() -> None:
    t = traza_de_error("chat", "hola", RuntimeError("password=secreta"), 50)
    assert t.error == "RuntimeError" and "secreta" not in t.model_dump_json()
