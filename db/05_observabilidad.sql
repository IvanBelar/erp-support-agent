-- =============================================================================
-- erp-support-agent · Observabilidad: una fila por request a /chat, /agente, /confirmar
-- Ejecutar en Supabase: SQL Editor → pegar → Run. Idempotente.
-- =============================================================================

create table if not exists trazas (
    id               uuid        primary key default gen_random_uuid(),
    created_at       timestamptz not null default now(),

    endpoint         text        not null check (endpoint in ('chat', 'agente', 'confirmar')),
    conversacion_id  uuid        references conversaciones (id) on delete set null,

    -- Qué se preguntó (enmascarado: sin emails, CUIT ni claves) y con qué versión del
    -- system prompt. No guardamos el prompt completo: pesado y con datos sensibles.
    pregunta         text,
    prompt_version   text,

    -- Resultado
    estado           text        not null,  -- ok | sin_informacion | requiere_confirmacion | limite_pasos | error
    error            text,                  -- tipo de error, nunca el stacktrace

    -- LLM
    modelo           text,                  -- el que respondió de verdad
    uso_fallback     boolean     not null default false,
    llamadas_llm     int         not null default 0,
    tokens_entrada   int         not null default 0,
    tokens_salida    int         not null default 0,
    costo_usd        numeric(12, 6) not null default 0,   -- ESTIMADO con precios de referencia

    latencia_ms      int         not null,

    -- Qué usó para responder
    herramientas     text[]      not null default '{}',   -- tools llamadas (en orden)
    fuentes          jsonb       not null default '[]',   -- chunks: documento, sección, similitud
    pasos            jsonb       not null default '[]'    -- traza del agente (args recortados)
);

create index if not exists idx_trazas_fecha    on trazas (created_at desc);
create index if not exists idx_trazas_endpoint on trazas (endpoint, created_at desc);

alter table trazas enable row level security;
revoke all on trazas from anon, authenticated;
