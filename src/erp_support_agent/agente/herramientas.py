"""Herramientas (tools) del agente: funciones que consultan o modifican el ERP.

Cada herramienta tiene:
- un CONTRATO para el LLM: nombre + descripción + JSON Schema de argumentos
  (generado por Pydantic desde la clase *Args*), y
- una IMPLEMENTACIÓN: SQL parametrizado contra Supabase.

Principios:
- El LLM no ejecuta nada: solo PIDE ejecutar una tool. Nuestro código valida los
  argumentos (Pydantic) y decide.
- Respuestas con señales explícitas ("encontrado": false, "disponibilidad": "agotado")
  para que el LLM no tenga huecos que rellenar inventando.
- Minimización de datos: devolvemos solo lo necesario (sin email ni teléfono).
- SQL siempre parametrizado (%(x)s): nunca concatenar texto del usuario o del LLM.
"""

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Literal

from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from erp_support_agent.rag.busqueda import Buscador
from erp_support_agent.seguridad import filtrar_fragmentos

log = logging.getLogger(__name__)

Disponibilidad = Literal["inmediata", "sobre_pedido", "agotado", "discontinuado"]


@dataclass(frozen=True)
class ContextoHerramientas:
    """Recursos que necesitan las herramientas (se inyecta: en tests se usan falsos)."""

    pool: AsyncConnectionPool
    buscador: Buscador | None = None
    umbral_rag: float = 0.68


# --- Utilidades -------------------------------------------------------------------

def palabras_para_like(texto: str) -> list[str]:
    """'Amoladora 230' → ['%amoladora%', '%230%'].

    Escapa % y _ (comodines de LIKE): si el usuario escribe "%", que busque un "%"
    literal y no "cualquier cosa".
    """
    palabras = re.findall(r"[\w.-]+", texto.lower())  # \w incluye letras con tilde
    return [f"%{_escapar_like(p)}%" for p in palabras[:6]]


def _escapar_like(texto: str) -> str:
    # En LIKE, la barra invertida es el carácter de escape: \% = "un % literal"
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def a_json(valor: Any) -> Any:
    """Convierte tipos de Postgres (Decimal, date) a tipos JSON."""
    if isinstance(valor, Decimal):
        return float(valor)
    if isinstance(valor, date):
        return valor.isoformat()
    if isinstance(valor, dict):
        return {k: a_json(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [a_json(v) for v in valor]
    return valor


def clasificar_disponibilidad(
    activo: bool, cantidad: int | None, sobre_pedido: bool
) -> Disponibilidad:
    """Regla de negocio del manual 'uso-erp > Consultar stock', en un solo lugar."""
    if not activo:
        return "discontinuado"
    if cantidad and cantidad > 0:
        return "inmediata"
    if sobre_pedido:
        return "sobre_pedido"
    return "agotado"


# --- Argumentos (contratos para el LLM) -------------------------------------------
# Las descripciones de los Field las LEE EL LLM: son parte del prompt.

class ConsultarStockArgs(BaseModel):
    consulta: str = Field(
        min_length=2, max_length=100,
        description="SKU exacto (ej. TAL-VOL-650) o palabras del nombre/categoría (ej. 'amoladora 230').",
    )


class BuscarClienteArgs(BaseModel):
    consulta: str = Field(
        min_length=2, max_length=100,
        description="Código (ej. CLI-0001), CUIT (ej. 30-71234567-1) o parte de la razón social.",
    )


class EstadoPedidoArgs(BaseModel):
    numero: str = Field(
        pattern=r"^(?i:PED-\d{4}-\d{4})$",
        description="Número de pedido con formato PED-AAAA-NNNN (ej. PED-2026-0003).",
    )


class CrearTicketArgs(BaseModel):
    codigo_cliente: str = Field(pattern=r"^(?i:CLI-\d{4})$", description="Código del cliente (CLI-NNNN).")
    categoria: Literal["devolucion", "garantia", "envio", "facturacion", "consulta"]
    asunto: str = Field(min_length=5, max_length=120, description="Resumen breve del problema.")
    descripcion: str = Field(min_length=10, max_length=1000, description="Detalle del problema.")
    prioridad: Literal["baja", "media", "alta"] = Field(
        default="media",
        description="alta solo si el cliente no puede trabajar o hay un pedido urgente en riesgo.",
    )
    numero_pedido: str | None = Field(
        default=None, pattern=r"^(?i:PED-\d{4}-\d{4})$",
        description="Obligatorio para devolucion, garantia y envio.",
    )


# --- Implementaciones -------------------------------------------------------------

_SQL_STOCK = """
select p.sku, p.nombre, p.marca, p.categoria, p.precio, p.activo, p.garantia_meses,
       s.cantidad, s.deposito,
       sp.plazo_entrega_dias, sp.pedido_minimo, (sp.producto_id is not null) as sobre_pedido
from productos p
left join stock s                   on s.producto_id  = p.id
left join productos_sobre_pedido sp on sp.producto_id = p.id
where p.sku = upper(%(q)s)
   or (select bool_and(p.nombre || ' ' || p.categoria || ' ' || p.marca ilike w)
       from unnest(%(palabras)s::text[]) as w)
order by (p.sku = upper(%(q)s)) desc, p.nombre
limit 5
"""


async def consultar_stock(ctx: ContextoHerramientas, args: ConsultarStockArgs) -> dict:
    async with ctx.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(_SQL_STOCK, {"q": args.consulta.strip(), "palabras": palabras_para_like(args.consulta)})
        filas = await cur.fetchall()

    productos = []
    for f in filas:
        disp = clasificar_disponibilidad(f["activo"], f["cantidad"], f["sobre_pedido"])
        productos.append({
            "sku": f["sku"], "nombre": f["nombre"], "marca": f["marca"], "precio_ars": f["precio"],
            "garantia_meses": f["garantia_meses"],
            "disponibilidad": disp,
            "stock_inmediato": {"cantidad": f["cantidad"] or 0, "deposito": f["deposito"]},
            "sobre_pedido": (
                {"plazo_entrega_dias": f["plazo_entrega_dias"], "pedido_minimo": f["pedido_minimo"]}
                if f["sobre_pedido"] else None
            ),
        })
    return a_json({"encontrado": bool(productos), "productos": productos})


_SQL_CLIENTE = """
select codigo, razon_social, cuit, tipo, ciudad
from clientes
where codigo = upper(%(q)s) or cuit = %(q)s
   or (select bool_and(razon_social ilike w) from unnest(%(palabras)s::text[]) as w)
order by codigo
limit 5
"""


async def buscar_cliente(ctx: ContextoHerramientas, args: BuscarClienteArgs) -> dict:
    async with ctx.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(_SQL_CLIENTE, {"q": args.consulta.strip(), "palabras": palabras_para_like(args.consulta)})
        clientes = await cur.fetchall()
    resultado: dict[str, Any] = {"encontrado": bool(clientes), "clientes": clientes}
    if len(clientes) > 1:
        # Regla del manual 'uso-erp > Buscar un cliente': nunca asumir.
        resultado["ambiguo"] = True
        resultado["instruccion"] = "Hay varios clientes: pedir al usuario que confirme cuál (por CUIT o ciudad)."
    return resultado


async def estado_pedido(ctx: ContextoHerramientas, args: EstadoPedidoArgs) -> dict:
    numero = args.numero.upper()
    async with ctx.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        await cur.execute(
            """
            select pe.id, pe.numero, pe.estado, pe.fecha, pe.total,
                   (current_date - pe.fecha) as dias_desde_el_pedido,
                   c.codigo as codigo_cliente, c.razon_social
            from pedidos pe join clientes c on c.id = pe.cliente_id
            where pe.numero = %s
            """,
            (numero,),
        )
        pedido = await cur.fetchone()
        if not pedido:
            return {"encontrado": False, "numero": numero}
        await cur.execute(
            """
            select pr.sku, pr.nombre, pi.cantidad, pi.precio_unitario
            from pedido_items pi join productos pr on pr.id = pi.producto_id
            where pi.pedido_id = %s order by pr.sku
            """,
            (pedido.pop("id"),),
        )
        items = await cur.fetchall()
    # dias_desde_el_pedido lo calcula la DB: los LLMs se equivocan con aritmética de fechas.
    return a_json({"encontrado": True, **pedido, "items": items})


async def crear_ticket(ctx: ContextoHerramientas, args: CrearTicketArgs) -> dict:
    """Acción SENSIBLE: escribe en la base. El bucle del agente pide confirmación antes."""
    if args.categoria in {"devolucion", "garantia", "envio"} and not args.numero_pedido:
        # Regla del manual 'uso-erp > Tickets de soporte'
        return {"creado": False, "error": f"Para un ticket de {args.categoria} el número de pedido es obligatorio."}

    async with ctx.pool.connection() as conn, conn.transaction(), conn.cursor(row_factory=dict_row) as cur:
        await cur.execute("select id from clientes where codigo = %s", (args.codigo_cliente.upper(),))
        cliente = await cur.fetchone()
        if not cliente:
            return {"creado": False, "error": f"No existe el cliente {args.codigo_cliente}."}

        pedido_id = None
        if args.numero_pedido:
            await cur.execute(
                "select id, cliente_id from pedidos where numero = %s", (args.numero_pedido.upper(),)
            )
            pedido = await cur.fetchone()
            if not pedido:
                return {"creado": False, "error": f"No existe el pedido {args.numero_pedido}."}
            if pedido["cliente_id"] != cliente["id"]:
                return {"creado": False, "error": "El pedido no pertenece a ese cliente."}
            pedido_id = pedido["id"]

        # Lock para que dos tickets simultáneos no obtengan el mismo número.
        await cur.execute("lock table tickets in share row exclusive mode")
        await cur.execute(
            """
            insert into tickets (numero, cliente_id, pedido_id, categoria, asunto, descripcion, prioridad)
            values ('TCK-' || lpad((select coalesce(max(substring(numero from 5)::int), 0) + 1
                                    from tickets)::text, 4, '0'),
                    %s, %s, %s, %s, %s, %s)
            returning numero, estado, prioridad, created_at
            """,
            (cliente["id"], pedido_id, args.categoria, args.asunto, args.descripcion, args.prioridad),
        )
        ticket = await cur.fetchone()
    return a_json({"creado": True, **ticket})


class BuscarEnManualesArgs(BaseModel):
    consulta: str = Field(
        min_length=3, max_length=300,
        description="Pregunta sobre políticas o procedimientos (devoluciones, garantías, uso del ERP).",
    )


async def buscar_en_manuales(ctx: ContextoHerramientas, args: BuscarEnManualesArgs) -> dict:
    """El RAG de la etapa 4 convertido en herramienta: el agente decide CUÁNDO consultarlo."""
    if ctx.buscador is None:
        return {"error": "La búsqueda en manuales no está disponible."}
    resultados = await ctx.buscador.buscar(args.consulta, 4)
    relevantes = [r for r in resultados if r.similitud >= ctx.umbral_rag]  # mismo umbral calibrado
    # 2ª barrera contra inyección indirecta (la 1ª está en la ingesta)
    relevantes, excluidos = filtrar_fragmentos(relevantes, lambda r: r.contenido)
    if excluidos:
        log.warning("buscar_en_manuales: %s fragmento(s) excluido(s) por posible inyección", excluidos)
    if not relevantes:
        return {"encontrado": False, "mensaje": "Los manuales no contienen información sobre esto."}
    return {
        "encontrado": True,
        "fragmentos": [
            {
                "fuente": f"{r.titulo} v{r.version} > {r.seccion}",  # lo que el agente debe citar
                "contenido": r.contenido,
                "similitud": round(r.similitud, 3),  # para las trazas (calidad del retrieval)
            }
            for r in relevantes
        ],
    }


# --- Registro ---------------------------------------------------------------------

@dataclass(frozen=True)
class Herramienta:
    nombre: str
    descripcion: str           # la lee el LLM para decidir CUÁNDO usarla
    args: type[BaseModel]
    funcion: Callable[[ContextoHerramientas, Any], Awaitable[dict]]
    sensible: bool = False     # True = requiere confirmación humana antes de ejecutarse

    def schema(self) -> dict:
        """JSON Schema de los argumentos, sin los 'title' que agrega Pydantic (ruido para el LLM)."""
        return _sin_titulos(self.args.model_json_schema())


def _sin_titulos(schema: Any) -> Any:
    if isinstance(schema, dict):
        return {k: _sin_titulos(v) for k, v in schema.items() if k != "title"}
    if isinstance(schema, list):
        return [_sin_titulos(v) for v in schema]
    return schema


HERRAMIENTAS: dict[str, Herramienta] = {
    h.nombre: h
    for h in [
        Herramienta(
            "consultar_stock",
            "Consulta disponibilidad, precio y garantía de productos. Si no hay stock inmediato, "
            "informa si se puede pedir al proveedor (plazo y mínimo) o si está agotado.",
            ConsultarStockArgs, consultar_stock,
        ),
        Herramienta(
            "buscar_cliente",
            "Busca clientes por código, CUIT o razón social. Si devuelve varios, hay que preguntar al usuario cuál es.",
            BuscarClienteArgs, buscar_cliente,
        ),
        Herramienta(
            "estado_pedido",
            "Devuelve estado, fecha, días transcurridos, cliente e ítems de un pedido.",
            EstadoPedidoArgs, estado_pedido,
        ),
        Herramienta(
            "buscar_en_manuales",
            "Busca en los manuales internos (políticas de devoluciones y garantías, procedimientos "
            "del ERP). Úsala para preguntas de reglas, plazos o cómo hacer algo.",
            BuscarEnManualesArgs, buscar_en_manuales,
        ),
        Herramienta(
            "crear_ticket",
            "Crea un ticket de soporte para un cliente. ACCIÓN SENSIBLE: requiere confirmación del usuario.",
            CrearTicketArgs, crear_ticket, sensible=True,
        ),
    ]
}
