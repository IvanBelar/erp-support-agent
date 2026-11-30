"""Repositorio de memoria: única parte que sabe que las conversaciones viven en Postgres.

Patrón repository: el resto del sistema habla con el Protocol `Memoria`
(en tests, con una implementación en memoria) y no ve SQL.
"""

import json
import secrets
import uuid
from datetime import timedelta
from typing import Protocol

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from erp_support_agent.agente.bucle import AccionPendiente
from erp_support_agent.memoria.contexto import EstadoConversacion, MensajeGuardado, estimar_tokens


class Memoria(Protocol):
    async def crear_conversacion(self) -> uuid.UUID: ...
    async def existe(self, conversacion_id: uuid.UUID) -> bool: ...
    async def cargar(self, conversacion_id: uuid.UUID) -> EstadoConversacion: ...
    async def agregar_mensajes(self, conversacion_id: uuid.UUID, mensajes: list[tuple[str, str]]) -> None: ...
    async def guardar_resumen(self, conversacion_id: uuid.UUID, resumen: str, hasta_seq: int) -> None: ...
    async def guardar_accion(self, conversacion_id: uuid.UUID, accion: AccionPendiente, ttl_s: int = 600) -> AccionPendiente: ...
    async def tomar_accion(self, accion_id: str) -> tuple[uuid.UUID, AccionPendiente] | None: ...


class MemoriaEnRAM:
    """Misma interfaz que MemoriaPostgres, pero en un diccionario.

    Para tests y desarrollo sin base. No sirve en producción: se pierde al
    reiniciar y no se comparte entre procesos.
    """

    def __init__(self) -> None:
        self.conversaciones: dict[uuid.UUID, dict] = {}
        self.acciones: dict[str, tuple[uuid.UUID, AccionPendiente, bool]] = {}

    async def crear_conversacion(self) -> uuid.UUID:
        conv_id = uuid.uuid4()
        self.conversaciones[conv_id] = {"resumen": None, "hasta": 0, "mensajes": []}
        return conv_id

    async def existe(self, conversacion_id: uuid.UUID) -> bool:
        return conversacion_id in self.conversaciones

    async def cargar(self, conversacion_id: uuid.UUID) -> EstadoConversacion:
        c = self.conversaciones[conversacion_id]
        return EstadoConversacion(c["resumen"], c["hasta"], [m for m in c["mensajes"] if m.seq > c["hasta"]])

    async def agregar_mensajes(self, conversacion_id: uuid.UUID, mensajes: list[tuple[str, str]]) -> None:
        lista = self.conversaciones[conversacion_id]["mensajes"]
        for rol, texto in mensajes:
            lista.append(MensajeGuardado(len(lista) + 1, rol, texto, estimar_tokens(texto)))

    async def guardar_resumen(self, conversacion_id: uuid.UUID, resumen: str, hasta_seq: int) -> None:
        self.conversaciones[conversacion_id].update(resumen=resumen, hasta=hasta_seq)

    async def guardar_accion(
        self, conversacion_id: uuid.UUID, accion: AccionPendiente, ttl_s: int = 600
    ) -> AccionPendiente:
        guardada = accion.model_copy(update={"id": secrets.token_urlsafe(16)})
        self.acciones[guardada.id] = (conversacion_id, guardada, False)
        return guardada

    async def tomar_accion(self, accion_id: str) -> tuple[uuid.UUID, AccionPendiente] | None:
        item = self.acciones.get(accion_id)
        if item is None or item[2]:
            return None
        self.acciones[accion_id] = (item[0], item[1], True)
        return item[0], item[1]


class MemoriaPostgres:
    def __init__(self, pool: AsyncConnectionPool) -> None:
        self._pool = pool

    async def crear_conversacion(self) -> uuid.UUID:
        async with self._pool.connection() as conn:
            cur = await conn.execute("insert into conversaciones default values returning id")
            (conv_id,) = await cur.fetchone()  # type: ignore[misc]
        return conv_id

    async def existe(self, conversacion_id: uuid.UUID) -> bool:
        async with self._pool.connection() as conn:
            cur = await conn.execute("select 1 from conversaciones where id = %s", (conversacion_id,))
            return await cur.fetchone() is not None

    async def cargar(self, conversacion_id: uuid.UUID) -> EstadoConversacion:
        async with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                "select resumen, resumen_hasta_seq from conversaciones where id = %s", (conversacion_id,)
            )
            conv = await cur.fetchone()
            if conv is None:
                raise KeyError(conversacion_id)
            # Solo los mensajes que NO están ya incluidos en el resumen
            await cur.execute(
                """
                select seq, rol, texto, tokens_estimados as tokens from mensajes
                where conversacion_id = %s and seq > %s order by seq
                """,
                (conversacion_id, conv["resumen_hasta_seq"]),
            )
            filas = await cur.fetchall()
        return EstadoConversacion(
            resumen=conv["resumen"],
            resumen_hasta_seq=conv["resumen_hasta_seq"],
            mensajes=[MensajeGuardado(**f) for f in filas],
        )

    async def agregar_mensajes(self, conversacion_id: uuid.UUID, mensajes: list[tuple[str, str]]) -> None:
        async with self._pool.connection() as conn, conn.transaction():
            # Bloquea la fila de la conversación: dos requests simultáneos de la misma
            # conversación no pueden calcular el mismo seq.
            await conn.execute(
                "select 1 from conversaciones where id = %s for update", (conversacion_id,)
            )
            cur = await conn.execute(
                "select coalesce(max(seq), 0) from mensajes where conversacion_id = %s", (conversacion_id,)
            )
            (ultimo,) = await cur.fetchone()  # type: ignore[misc]
            for i, (rol, texto) in enumerate(mensajes, start=1):
                await conn.execute(
                    """
                    insert into mensajes (conversacion_id, seq, rol, texto, tokens_estimados)
                    values (%s, %s, %s, %s, %s)
                    """,
                    (conversacion_id, ultimo + i, rol, texto, estimar_tokens(texto)),
                )
            await conn.execute(
                "update conversaciones set actualizada_en = now() where id = %s", (conversacion_id,)
            )

    async def guardar_resumen(self, conversacion_id: uuid.UUID, resumen: str, hasta_seq: int) -> None:
        async with self._pool.connection() as conn:
            await conn.execute(
                "update conversaciones set resumen = %s, resumen_hasta_seq = %s where id = %s",
                (resumen, hasta_seq, conversacion_id),
            )

    async def guardar_accion(
        self, conversacion_id: uuid.UUID, accion: AccionPendiente, ttl_s: int = 600
    ) -> AccionPendiente:
        guardada = accion.model_copy(update={"id": secrets.token_urlsafe(16)})
        async with self._pool.connection() as conn:
            await conn.execute(
                """
                insert into acciones_pendientes (id, conversacion_id, herramienta, args, vence_en)
                values (%s, %s, %s, %s, now() + %s)
                """,
                (guardada.id, conversacion_id, guardada.herramienta,
                 json.dumps(guardada.args), timedelta(seconds=ttl_s)),
            )
        return guardada

    async def tomar_accion(self, accion_id: str) -> tuple[uuid.UUID, AccionPendiente] | None:
        """Marca la acción como usada y la devuelve, en UNA sola sentencia atómica.

        Si dos requests confirman a la vez, solo uno ve `usada_en is null`:
        el otro recibe None. Así nunca se ejecuta dos veces.
        """
        async with self._pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(
                """
                update acciones_pendientes set usada_en = now()
                where id = %s and usada_en is null and vence_en > now()
                returning conversacion_id, herramienta, args
                """,
                (accion_id,),
            )
            fila = await cur.fetchone()
        if fila is None:
            return None
        accion = AccionPendiente(herramienta=fila["herramienta"], args=fila["args"], id=accion_id)
        return fila["conversacion_id"], accion
