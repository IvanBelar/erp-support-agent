"""Tests del chunking: código puro, sin red ni base de datos."""

from datetime import date
from pathlib import Path

import pytest

from erp_support_agent.rag.chunking import (
    Documento,
    chunkear,
    leer_archivo,
    leer_documento,
    normalizar,
    partir_texto,
)

MANUALES = Path(__file__).resolve().parent.parent / "data" / "manuales"

DOC_MINIMO = """---
documento: prueba
titulo: Manual de prueba
version: 1.0
fecha_vigencia: 2026-01-01
---

# Manual de prueba

Intro que no pertenece a ninguna sección.

## Primera

Texto uno.

## Segunda

Texto dos.
"""


def test_leer_documento_separa_metadatos_y_cuerpo() -> None:
    doc = leer_documento(DOC_MINIMO)

    assert doc.documento == "prueba"
    assert doc.version == "1.0"
    assert doc.fecha_vigencia == date(2026, 1, 1)
    assert "---" not in doc.cuerpo


def test_documento_sin_front_matter_falla() -> None:
    with pytest.raises(ValueError, match="front matter"):
        leer_documento("# Sin metadatos\n\n## Sección\n\nTexto")


def test_documento_con_metadatos_incompletos_falla() -> None:
    with pytest.raises(ValueError, match="version"):
        leer_documento("---\ndocumento: x\ntitulo: X\nfecha_vigencia: 2026-01-01\n---\n## A\n\nb")


def test_normalizar_unifica_finales_de_linea_y_espacios() -> None:
    assert normalizar("a  \r\nb\r\n\r\n\r\n\r\nc\n") == "a\nb\n\nc"


def test_chunkear_un_chunk_por_seccion_con_metadatos() -> None:
    chunks = chunkear(leer_documento(DOC_MINIMO))

    assert [c.seccion for c in chunks] == ["Primera", "Segunda"]
    assert [c.chunk_index for c in chunks] == [0, 1]
    assert all(c.documento == "prueba" and c.version == "1.0" for c in chunks)
    assert "Intro" not in " ".join(c.contenido for c in chunks)


def test_texto_para_embedding_incluye_titulo_y_seccion() -> None:
    chunk = chunkear(leer_documento(DOC_MINIMO))[0]

    assert chunk.texto_para_embedding.startswith("Manual de prueba > Primera")
    assert len(chunk.contenido_hash) == 64  # sha256 en hexadecimal


def test_partir_texto_corto_no_se_parte() -> None:
    assert partir_texto("corto", max_chars=100, overlap_chars=10) == ["corto"]


def test_partir_texto_largo_respeta_maximo_y_tiene_overlap() -> None:
    lineas = [f"Línea número {i} con algo de texto de relleno." for i in range(30)]
    trozos = partir_texto("\n".join(lineas), max_chars=200, overlap_chars=60)

    assert len(trozos) > 1
    assert all(len(t) <= 200 for t in trozos)
    for anterior, siguiente in zip(trozos, trozos[1:]):
        # Overlap: la última línea del trozo anterior se repite al inicio del siguiente
        assert siguiente.startswith(anterior.split("\n")[-1])
    # No se pierde ninguna línea
    assert all(any(l in t for t in trozos) for l in lineas)


def test_partir_texto_linea_gigante_se_corta_igual() -> None:
    trozos = partir_texto("x" * 500, max_chars=200, overlap_chars=50)
    assert all(len(t) <= 200 for t in trozos)


def test_overlap_mayor_que_maximo_es_error() -> None:
    with pytest.raises(ValueError):
        partir_texto("x" * 500, max_chars=100, overlap_chars=100)


def test_manuales_reales_producen_chunks_validos() -> None:
    docs: list[Documento] = [leer_archivo(p) for p in sorted(MANUALES.glob("*.md"))]
    chunks = [c for d in docs for c in chunkear(d)]

    assert len(chunks) == 18  # hoy: 1 chunk por sección (7 + 5 + 6)
    assert all(len(c.contenido) <= 1000 for c in chunks)
    # Clave única de la tabla: (documento, version, chunk_index)
    claves = {(c.documento, c.version, c.chunk_index) for c in chunks}
    assert len(claves) == len(chunks)
