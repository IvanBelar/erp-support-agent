"""Leer manuales markdown, normalizarlos y cortarlos en chunks.

Estrategia (ver docs/DECISIONES.md, etapa 3):
1. Separar el front matter (metadatos) del cuerpo.
2. Normalizar el texto (saltos de línea, espacios, Unicode).
3. Cortar por sección `## `: cada sección trata UN tema → es la unidad natural.
4. Si una sección supera `max_chars`, subdividirla por párrafos/líneas con
   `overlap_chars` de solapamiento, para no cortar una idea a la mitad.

Todo es código puro (sin red ni DB): fácil de testear.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# ~1000 caracteres ≈ 200-250 tokens en español. Todas las secciones actuales
# (254-654 chars) entran enteras; el límite protege contra secciones futuras largas.
MAX_CHARS = 1000
# ~15 % del máximo: suficiente para repetir la última idea del chunk anterior.
OVERLAP_CHARS = 150

_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
_SECCION = re.compile(r"^## +(.+)$", re.MULTILINE)


@dataclass(frozen=True)
class Documento:
    """Un manual ya leído: metadatos + cuerpo normalizado."""

    documento: str
    titulo: str
    version: str
    fecha_vigencia: date
    cuerpo: str


@dataclass(frozen=True)
class Chunk:
    """Un fragmento listo para embeddear y guardar en `documento_chunks`."""

    documento: str
    titulo: str
    version: str
    fecha_vigencia: date
    seccion: str
    chunk_index: int
    contenido: str

    @property
    def texto_para_embedding(self) -> str:
        """Lo que se embebe: título y sección + contenido.

        Anteponer el contexto ("Política de garantías > Qué no cubre") hace que
        un chunk corto como "Desgaste normal de piezas..." quede ubicado en el
        tema correcto del "mapa de significados".
        """
        return f"{self.titulo} > {self.seccion}\n\n{self.contenido}"

    @property
    def contenido_hash(self) -> str:
        return hashlib.sha256(self.texto_para_embedding.encode("utf-8")).hexdigest()


def normalizar(texto: str) -> str:
    """Deja el texto en una forma canónica para que el mismo contenido dé el mismo hash."""
    texto = unicodedata.normalize("NFC", texto)  # "á" siempre como 1 carácter, no "a" + tilde
    texto = texto.replace("\r\n", "\n").replace("\r", "\n")  # finales de línea de Windows
    texto = re.sub(r"[ \t]+\n", "\n", texto)  # espacios al final de línea
    texto = re.sub(r"\n{3,}", "\n\n", texto)  # como mucho una línea en blanco seguida
    return texto.strip()


def leer_documento(texto: str) -> Documento:
    """Separa front matter y cuerpo. Lanza ValueError si faltan metadatos."""
    texto = normalizar(texto) + "\n"
    match = _FRONT_MATTER.match(texto)
    if not match:
        raise ValueError("el documento no tiene front matter (bloque --- al inicio)")

    meta: dict[str, str] = {}
    for linea in match.group(1).splitlines():
        if ":" in linea:
            clave, valor = linea.split(":", 1)
            meta[clave.strip()] = valor.strip()

    faltan = {"documento", "titulo", "version", "fecha_vigencia"} - meta.keys()
    if faltan:
        raise ValueError(f"faltan metadatos: {sorted(faltan)}")

    return Documento(
        documento=meta["documento"],
        titulo=meta["titulo"],
        version=meta["version"],
        fecha_vigencia=date.fromisoformat(meta["fecha_vigencia"]),
        cuerpo=texto[match.end() :].strip(),
    )


def leer_archivo(ruta: Path) -> Documento:
    return leer_documento(ruta.read_text(encoding="utf-8"))


def dividir_en_secciones(cuerpo: str) -> list[tuple[str, str]]:
    """Devuelve [(título_sección, texto)]. Ignora el `# Título` y lo previo a la 1ª sección."""
    marcas = list(_SECCION.finditer(cuerpo))
    secciones = []
    for i, m in enumerate(marcas):
        fin = marcas[i + 1].start() if i + 1 < len(marcas) else len(cuerpo)
        texto = cuerpo[m.end() : fin].strip()
        if texto:
            secciones.append((m.group(1).strip(), texto))
    return secciones


def partir_texto(texto: str, max_chars: int = MAX_CHARS, overlap_chars: int = OVERLAP_CHARS) -> list[str]:
    """Parte un texto largo en trozos <= max_chars, respetando líneas/párrafos.

    Overlap: cada trozo nuevo arranca repitiendo las últimas líneas del anterior
    (hasta `overlap_chars`), para que una idea que cruza el corte no se pierda.
    """
    if overlap_chars >= max_chars:
        raise ValueError("overlap_chars debe ser menor que max_chars")
    if len(texto) <= max_chars:
        return [texto]

    # Unidades = líneas no vacías (párrafos, ítems de lista, filas de tabla).
    unidades: list[str] = []
    for linea in (l for l in texto.split("\n") if l.strip()):
        # Caso raro: una sola línea más larga que el máximo → corte duro por caracteres.
        while len(linea) > max_chars:
            unidades.append(linea[:max_chars])
            linea = linea[max_chars - overlap_chars :]
        unidades.append(linea)

    trozos: list[str] = []
    actual: list[str] = []
    for unidad in unidades:
        candidato = "\n".join([*actual, unidad])
        if actual and len(candidato) > max_chars:
            trozos.append("\n".join(actual))
            # Arrastrar las últimas líneas que entren en el overlap
            arrastre: list[str] = []
            for previa in reversed(actual):
                if len("\n".join([previa, *arrastre])) > overlap_chars:
                    break
                arrastre.insert(0, previa)
            actual = arrastre
        actual.append(unidad)
    trozos.append("\n".join(actual))
    return trozos


def chunkear(doc: Documento, max_chars: int = MAX_CHARS, overlap_chars: int = OVERLAP_CHARS) -> list[Chunk]:
    chunks: list[Chunk] = []
    for seccion, texto in dividir_en_secciones(doc.cuerpo):
        for trozo in partir_texto(texto, max_chars, overlap_chars):
            chunks.append(
                Chunk(
                    documento=doc.documento,
                    titulo=doc.titulo,
                    version=doc.version,
                    fecha_vigencia=doc.fecha_vigencia,
                    seccion=seccion,
                    chunk_index=len(chunks),
                    contenido=trozo,
                )
            )
    return chunks
