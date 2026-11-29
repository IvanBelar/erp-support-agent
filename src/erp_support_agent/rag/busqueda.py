"""Búsqueda por similitud: pregunta → embedding → chunks más cercanos en pgvector."""

from typing import Protocol

from psycopg.rows import class_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from erp_support_agent.rag.embeddings import EmbeddingProvider
from erp_support_agent.rag.ingesta import vector_a_sql


class ResultadoBusqueda(BaseModel):
    documento: str
    titulo: str
    version: str
    seccion: str
    chunk_index: int
    contenido: str
    similitud: float  # 1 = idéntico en significado; ver demo_embeddings.py


class Buscador(Protocol):
    """Interfaz que usa el endpoint. En tests se reemplaza por un buscador falso."""

    modelo: str

    async def buscar(self, pregunta: str, k: int) -> list[ResultadoBusqueda]: ...


# `<=>` es la DISTANCIA coseno de pgvector (0 = igual, 2 = opuesto).
# Similitud = 1 - distancia. Ordenamos por la distancia (no por la similitud)
# para que Postgres pueda usar el índice HNSW.
# Filtramos por modelo: nunca comparar vectores de modelos distintos.
_SQL = """
select documento, titulo, version, seccion, chunk_index, contenido,
       1 - (embedding <=> %(q)s::extensions.vector) as similitud
from documento_chunks
where modelo_embedding = %(modelo)s
order by embedding <=> %(q)s::extensions.vector
limit %(k)s
"""


class BuscadorPgvector:
    def __init__(self, pool: AsyncConnectionPool, proveedor: EmbeddingProvider) -> None:
        self._pool = pool
        self._proveedor = proveedor
        self.modelo = proveedor.modelo

    async def buscar(self, pregunta: str, k: int) -> list[ResultadoBusqueda]:
        # La pregunta se embebe como "consulta" (RETRIEVAL_QUERY), los chunks como "documento".
        [vector] = await self._proveedor.embed([pregunta], "consulta")
        async with self._pool.connection() as conn:
            # class_row: cada fila se convierte directo en un ResultadoBusqueda
            async with conn.cursor(row_factory=class_row(ResultadoBusqueda)) as cur:
                await cur.execute(
                    _SQL, {"q": vector_a_sql(vector), "modelo": self.modelo, "k": k}
                )
                return await cur.fetchall()
