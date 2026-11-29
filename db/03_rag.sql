-- =============================================================================
-- erp-support-agent · RAG: tabla de chunks con embeddings (pgvector)
-- Ejecutar en Supabase: SQL Editor → pegar → Run. Idempotente.
-- =============================================================================

-- pgvector agrega el tipo `vector` y los operadores de distancia.
-- Supabase recomienda instalar extensiones en el schema `extensions`, no en `public`.
create extension if not exists vector with schema extensions;

create table if not exists documento_chunks (
    id                bigint generated always as identity primary key,

    -- Metadatos del documento (vienen del front matter): la "etiqueta de la fotocopia"
    documento         text        not null,               -- ej. devoluciones
    titulo            text        not null,               -- ej. Política de devoluciones
    version           text        not null,               -- ej. 1.2
    fecha_vigencia    date        not null,

    -- Ubicación del chunk dentro del documento
    seccion           text        not null,               -- ej. Plazo para devolver un producto
    chunk_index       int         not null,               -- orden dentro del documento

    contenido         text        not null,               -- el texto que se le mostrará al LLM
    contenido_hash    text        not null,               -- sha256: detectar si cambió y no re-embeddear

    -- 768 dimensiones: tamaño elegido para gemini-embedding-001 (ver DECISIONES.md)
    embedding         extensions.vector(768) not null,
    -- Vectores de modelos distintos NO son comparables: guardamos cuál se usó
    modelo_embedding  text        not null,

    created_at        timestamptz not null default now(),

    unique (documento, version, chunk_index)
);

-- Índice HNSW para búsqueda aproximada por distancia coseno.
-- Con ~30 chunks Postgres podría recorrer todo (seq scan) sin problema;
-- el índice es para que la solución escale a miles de documentos.
create index if not exists idx_chunks_embedding
    on documento_chunks
    using hnsw (embedding extensions.vector_cosine_ops);

create index if not exists idx_chunks_documento on documento_chunks (documento, version);

-- Misma política de seguridad que el resto de las tablas
alter table documento_chunks enable row level security;
revoke all on documento_chunks from anon, authenticated;
