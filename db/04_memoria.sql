-- =============================================================================
-- erp-support-agent · Memoria: conversaciones, mensajes y acciones pendientes
-- Ejecutar en Supabase: SQL Editor → pegar → Run. Idempotente.
-- =============================================================================

-- Una conversación = un hilo de chat. El id es un UUID aleatorio: no se puede
-- adivinar el id de una conversación ajena (no hay login en este proyecto).
create table if not exists conversaciones (
    id              uuid        primary key default gen_random_uuid(),
    creada_en       timestamptz not null default now(),
    actualizada_en  timestamptz not null default now(),

    -- Memoria "comprimida": resumen de los mensajes viejos que ya no se mandan
    -- completos al LLM. resumen_hasta_seq = último mensaje incluido en el resumen.
    resumen            text,
    resumen_hasta_seq  int not null default 0
);

-- Solo lo que dijeron el usuario y el asistente (no los resultados de tools:
-- son grandes y se vuelven obsoletos; si hacen falta, el agente vuelve a consultar).
create table if not exists mensajes (
    id               bigint      generated always as identity primary key,
    conversacion_id  uuid        not null references conversaciones (id) on delete cascade,
    seq              int         not null,            -- orden dentro de la conversación: 1, 2, 3...
    rol              text        not null check (rol in ('user', 'assistant')),
    texto            text        not null,
    tokens_estimados int         not null default 0,  -- para el presupuesto del context builder
    created_at       timestamptz not null default now(),
    unique (conversacion_id, seq)
);

create index if not exists idx_mensajes_conversacion on mensajes (conversacion_id, seq);

-- Human-in-the-loop persistente (reemplaza el almacén en memoria de la etapa 5):
-- sobrevive a reinicios del servidor y funciona con varios workers.
create table if not exists acciones_pendientes (
    id               text        primary key,          -- token aleatorio (secrets.token_urlsafe)
    conversacion_id  uuid        not null references conversaciones (id) on delete cascade,
    herramienta      text        not null,
    args             jsonb       not null,             -- args YA validados: lo que se ejecutará
    vence_en         timestamptz not null,
    usada_en         timestamptz,                      -- null = todavía no se usó
    created_at       timestamptz not null default now()
);

-- Misma política de seguridad que el resto
alter table conversaciones      enable row level security;
alter table mensajes            enable row level security;
alter table acciones_pendientes enable row level security;
revoke all on conversaciones, mensajes, acciones_pendientes from anon, authenticated;
