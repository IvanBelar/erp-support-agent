"""Tests de la etapa 2: formato de los manuales y que los datos sean ficticios.

No tocan la base de datos (eso llegará con la conexión en la etapa 3):
validan los archivos del repo, que es lo que se versiona.
"""

import re
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MANUALES = sorted((ROOT / "data" / "manuales").glob("*.md"))
SEED = ROOT / "db" / "02_seed.sql"

CAMPOS_OBLIGATORIOS = {"documento", "titulo", "version", "fecha_vigencia", "area"}


def leer_front_matter(texto: str) -> dict[str, str]:
    """Extrae el bloque `---` inicial como dict simple clave: valor.

    Alternativa: python-frontmatter o PyYAML. Para 5 campos planos no hace
    falta una dependencia; en la etapa 3 decidiremos si la ingesta la usa.
    """
    match = re.match(r"^---\n(.*?)\n---\n", texto, re.DOTALL)
    assert match, "el manual debe empezar con un bloque front matter entre ---"
    pares = (linea.split(":", 1) for linea in match.group(1).splitlines() if linea.strip())
    return {clave.strip(): valor.strip() for clave, valor in pares}


def test_hay_tres_manuales() -> None:
    assert [m.stem for m in MANUALES] == ["devoluciones", "garantias", "uso-erp"]


# parametrize = un test por manual (como test.each en Jest)
@pytest.mark.parametrize("manual", MANUALES, ids=lambda p: p.stem)
def test_manual_tiene_metadatos_validos(manual: Path) -> None:
    meta = leer_front_matter(manual.read_text(encoding="utf-8"))

    assert CAMPOS_OBLIGATORIOS <= meta.keys()          # <= es "es subconjunto de"
    assert meta["documento"] == manual.stem
    assert re.fullmatch(r"\d+\.\d+", meta["version"])
    date.fromisoformat(meta["fecha_vigencia"])        # lanza ValueError si no es fecha


@pytest.mark.parametrize("manual", MANUALES, ids=lambda p: p.stem)
def test_manual_tiene_secciones(manual: Path) -> None:
    """Las secciones `## ` serán la unidad natural de chunking en la etapa 3."""
    secciones = re.findall(r"^## .+", manual.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(secciones) >= 4


def test_seed_solo_usa_emails_de_ejemplo() -> None:
    """Regla del proyecto: datos 100 % ficticios. Ningún email real en el seed."""
    emails = re.findall(r"[\w.+-]+@[\w.-]+", SEED.read_text(encoding="utf-8"))
    assert emails, "el seed debería tener emails"
    assert all(e.endswith(".example.com") for e in emails), emails
