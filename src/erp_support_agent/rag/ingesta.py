"""Ingesta: manual → chunks → embeddings → tabla `documento_chunks`.

Es incremental: solo se embeben los chunks nuevos o modificados (comparando el
hash del texto y el modelo). Re-ejecutarla sin cambios no gasta ni un request.
Se guarda solo la versión vigente de cada documento; las anteriores se borran.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

import psycopg

from erp_support_agent.rag.chunking import Chunk, Documento, chunkear
from erp_support_agent.rag.embeddings import EmbeddingProvider
from erp_support_agent.seguridad import filtrar_fragmentos

log = logging.getLogger(__name__)

# (version, chunk_index) -> (contenido_hash, modelo_embedding)
Existentes = dict[tuple[str, int], tuple[str, str]]


@dataclass(frozen=True)
class ResultadoIngesta:
    documento: str
    version: str
    chunks: int
    embebidos: int  # cuántos se mandaron al proveedor (lo que cuesta dinero)
    borrados: int
    excluidos: int = 0  # fragmentos con forma de instrucción para la IA (inyección indirecta)


def vector_a_sql(v: Sequence[float]) -> str:
    """pgvector acepta el formato texto '[0.1,0.2,...]' + cast a vector."""
    return "[" + ",".join(f"{x:.7g}" for x in v) + "]"


def planificar(chunks: Sequence[Chunk], existentes: Existentes, modelo: str) -> list[Chunk]:
    """Devuelve los chunks que hay que (re)embeddear. Lógica pura → fácil de testear."""
    return [
        c
        for c in chunks
        if existentes.get((c.version, c.chunk_index)) != (c.contenido_hash, modelo)
    ]


async def ingerir_documento(
    conn: psycopg.AsyncConnection, doc: Documento, proveedor: EmbeddingProvider
) -> ResultadoIngesta:
    todos = chunkear(doc)
    # Defensa contra inyección indirecta EN LA FUENTE: un fragmento que da órdenes a
    # "la IA" nunca entra a la base. Se informa para que una persona revise el manual.
    chunks, _ = filtrar_fragmentos(todos, lambda c: c.contenido)
    excluidos = [c.chunk_index for c in todos if c not in chunks]
    for idx in excluidos:
        log.warning("ingesta: %s chunk %s excluido por posible prompt injection", doc.documento, idx)

    cur = await conn.execute(
        "select version, chunk_index, contenido_hash, modelo_embedding "
        "from documento_chunks where documento = %s",
        (doc.documento,),
    )
    existentes: Existentes = {(r[0], r[1]): (r[2], r[3]) for r in await cur.fetchall()}

    pendientes = planificar(chunks, existentes, proveedor.modelo)
    vectores = (
        await proveedor.embed([c.texto_para_embedding for c in pendientes], "documento")
        if pendientes
        else []
    )

    # Transacción: o se actualiza el documento entero o no se toca nada.
    async with conn.transaction():
        for c, v in zip(pendientes, vectores, strict=True):
            await conn.execute(
                """
                insert into documento_chunks
                    (documento, titulo, version, fecha_vigencia, seccion, chunk_index,
                     contenido, contenido_hash, embedding, modelo_embedding)
                values (%s, %s, %s, %s, %s, %s, %s, %s, %s::extensions.vector, %s)
                on conflict (documento, version, chunk_index) do update set
                    titulo = excluded.titulo,
                    fecha_vigencia = excluded.fecha_vigencia,
                    seccion = excluded.seccion,
                    contenido = excluded.contenido,
                    contenido_hash = excluded.contenido_hash,
                    embedding = excluded.embedding,
                    modelo_embedding = excluded.modelo_embedding
                """,
                (c.documento, c.titulo, c.version, c.fecha_vigencia, c.seccion,
                 c.chunk_index, c.contenido, c.contenido_hash, vector_a_sql(v),
                 proveedor.modelo),
            )
        # Borrar versiones viejas, chunks sobrantes (si el documento se acortó)
        # y chunks excluidos por seguridad (si ya estaban guardados de antes)
        cur = await conn.execute(
            "delete from documento_chunks where documento = %s "
            "and (version <> %s or chunk_index >= %s or chunk_index = any(%s))",
            (doc.documento, doc.version, len(todos), excluidos),
        )
        borrados = cur.rowcount

    return ResultadoIngesta(
        doc.documento, doc.version, len(chunks), len(pendientes), borrados, len(excluidos)
    )
