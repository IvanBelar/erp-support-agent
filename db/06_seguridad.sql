-- =============================================================================
-- erp-support-agent · Seguridad: alertas de prompt injection / fugas en cada traza
-- Ejecutar en Supabase: SQL Editor → pegar → Run. Idempotente.
-- =============================================================================

-- Ej.: {'entrada:ignorar_instrucciones', 'fragmentos_excluidos:1', 'salida:system_prompt'}
alter table trazas add column if not exists alertas text[] not null default '{}';

create index if not exists idx_trazas_con_alertas
    on trazas (created_at desc) where cardinality(alertas) > 0;
