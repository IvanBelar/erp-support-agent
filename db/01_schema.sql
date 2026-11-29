-- =============================================================================
-- erp-support-agent · Esquema del ERP ficticio (distribuidora de herramientas)
-- Ejecutar en Supabase: SQL Editor → pegar → Run.  Es idempotente para tablas
-- (IF NOT EXISTS), así que se puede correr más de una vez sin romper nada.
-- =============================================================================

-- ---------------------------------------------------------------------------
-- Clientes
-- ---------------------------------------------------------------------------
create table if not exists clientes (
    id            bigint generated always as identity primary key,
    codigo        text        not null unique,               -- ej. CLI-0001
    razon_social  text        not null,
    cuit          text        not null unique,               -- ficticio
    tipo          text        not null
                  check (tipo in ('minorista', 'mayorista', 'empresa')),
    email         text        not null,
    telefono      text,
    ciudad        text        not null,
    created_at    timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Productos (catálogo)
-- ---------------------------------------------------------------------------
create table if not exists productos (
    id              bigint generated always as identity primary key,
    sku             text          not null unique,           -- ej. TAL-BOS-650
    nombre          text          not null,
    marca           text          not null,
    categoria       text          not null,                  -- taladros, amoladoras...
    descripcion     text,
    precio          numeric(12,2) not null check (precio >= 0),
    garantia_meses  int           not null default 12 check (garantia_meses >= 0),
    activo          boolean       not null default true
);

-- ---------------------------------------------------------------------------
-- Stock inmediato: lo que hay físicamente en depósito.
-- Relación 1 a 1 con productos (producto_id es a la vez PK y FK).
-- ---------------------------------------------------------------------------
create table if not exists stock (
    producto_id    bigint      primary key references productos (id) on delete cascade,
    cantidad       int         not null check (cantidad >= 0),
    deposito       text        not null default 'Central',
    actualizado_at timestamptz not null default now()
);

-- ---------------------------------------------------------------------------
-- Productos sobre pedido: no se tienen en depósito, se encargan al proveedor.
-- La tool `consultar_stock` (etapa 5) usará esta tabla como fallback.
-- ---------------------------------------------------------------------------
create table if not exists productos_sobre_pedido (
    producto_id         bigint primary key references productos (id) on delete cascade,
    proveedor           text   not null,
    plazo_entrega_dias  int    not null check (plazo_entrega_dias > 0),
    pedido_minimo       int    not null default 1 check (pedido_minimo > 0)
);

-- ---------------------------------------------------------------------------
-- Pedidos de clientes + sus líneas (items)
-- ---------------------------------------------------------------------------
create table if not exists pedidos (
    id          bigint generated always as identity primary key,
    numero      text          not null unique,               -- ej. PED-2026-0001
    cliente_id  bigint        not null references clientes (id),
    estado      text          not null
                check (estado in ('pendiente', 'confirmado', 'en_preparacion',
                                  'enviado', 'entregado', 'cancelado')),
    fecha       date          not null default current_date,
    total       numeric(12,2) not null default 0 check (total >= 0)
);

create table if not exists pedido_items (
    pedido_id        bigint        not null references pedidos (id) on delete cascade,
    producto_id      bigint        not null references productos (id),
    cantidad         int           not null check (cantidad > 0),
    precio_unitario  numeric(12,2) not null check (precio_unitario >= 0),
    primary key (pedido_id, producto_id)
);

-- ---------------------------------------------------------------------------
-- Tickets de soporte
-- ---------------------------------------------------------------------------
create table if not exists tickets (
    id           bigint generated always as identity primary key,
    numero       text        not null unique,                -- ej. TCK-0001
    cliente_id   bigint      not null references clientes (id),
    pedido_id    bigint      references pedidos (id),        -- opcional
    categoria    text        not null
                 check (categoria in ('devolucion', 'garantia', 'envio',
                                      'facturacion', 'consulta')),
    asunto       text        not null,
    descripcion  text        not null,
    estado       text        not null default 'abierto'
                 check (estado in ('abierto', 'en_progreso', 'resuelto', 'cerrado')),
    prioridad    text        not null default 'media'
                 check (prioridad in ('baja', 'media', 'alta')),
    created_at   timestamptz not null default now()
);

-- Índices para las búsquedas que harán las tools del agente
create index if not exists idx_pedidos_cliente  on pedidos (cliente_id);
create index if not exists idx_tickets_cliente  on tickets (cliente_id);
create index if not exists idx_productos_nombre on productos (lower(nombre));

-- ---------------------------------------------------------------------------
-- Seguridad: Row Level Security (RLS)
-- Supabase expone cada tabla por una API REST pública con la "anon key".
-- Activar RLS SIN políticas = nadie entra por esa API pública.
-- Nuestro backend se conectará con credenciales de servidor, que no pasan por RLS.
-- ---------------------------------------------------------------------------
alter table clientes               enable row level security;
alter table productos              enable row level security;
alter table stock                  enable row level security;
alter table productos_sobre_pedido enable row level security;
alter table pedidos                enable row level security;
alter table pedido_items           enable row level security;
alter table tickets                enable row level security;

-- Segunda barrera (defensa en profundidad): quitar permisos a los roles que usa
-- la Data API pública de Supabase. `anon` = visitante sin login,
-- `authenticated` = usuario logueado por Supabase Auth. Ninguno los necesita:
-- solo nuestro backend accede a estas tablas.
revoke all on all tables in schema public from anon, authenticated;
