"""Demo didáctica: qué es un embedding y cómo se mide la similitud.

Convierte frases en vectores con Gemini y compara la pregunta contra cada frase
usando similitud coseno. No guarda nada; es solo para entender el concepto.
Uso:  uv run python scripts/demo_embeddings.py
"""

import math
import sys

import httpx

from erp_support_agent.config import get_settings

MODELO = "models/gemini-embedding-001"
DIMENSIONES = 768  # el modelo admite 768, 1536 o 3072; ver docs/DECISIONES.md

PREGUNTA = "¿Puedo devolver una herramienta que compré hace dos semanas?"
FRASES = [
    "El cliente tiene 10 días corridos desde la entrega para solicitar la devolución.",
    "Pasado el plazo no se aceptan reintegros por arrepentimiento.",
    "La garantía cubre defectos de fabricación durante 12 meses.",
    "El depósito Norte puede demorar un día hábil más en los envíos.",
    "La amoladora angular de 115 mm tiene traba de eje.",
]


def embed(textos: list[str], key: str) -> list[list[float]]:
    """Pide a Gemini un vector por texto (una sola llamada HTTP para todos: batch)."""
    body = {
        "requests": [
            {
                "model": MODELO,
                "content": {"parts": [{"text": t}]},
                "outputDimensionality": DIMENSIONES,
            }
            for t in textos
        ]
    }
    r = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/{MODELO}:batchEmbedContents",
        headers={"x-goog-api-key": key},
        json=body,
        timeout=30,
    )
    r.raise_for_status()
    return [e["values"] for e in r.json()["embeddings"]]


def coseno(a: list[float], b: list[float]) -> float:
    """Similitud coseno: 1 = misma dirección (mismo significado), ~0 = sin relación."""
    producto = sum(x * y for x, y in zip(a, b, strict=True))
    return producto / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    key = get_settings().gemini_api_key
    assert key is not None, "Falta GEMINI_API_KEY en .env"

    vectores = embed([PREGUNTA, *FRASES], key.get_secret_value())
    v_pregunta, v_frases = vectores[0], vectores[1:]

    print(f"Cada texto se convirtió en un vector de {len(v_pregunta)} números.")
    print(f"Primeros 5 números de la pregunta: {[round(x, 4) for x in v_pregunta[:5]]}\n")
    print(f"PREGUNTA: {PREGUNTA}\n")
    ranking = sorted(zip(FRASES, v_frases), key=lambda fv: coseno(v_pregunta, fv[1]), reverse=True)
    for frase, v in ranking:
        sim = coseno(v_pregunta, v)
        print(f"  {sim:.3f}  {'█' * int(sim * 40):<40}  {frase}")


if __name__ == "__main__":
    main()
