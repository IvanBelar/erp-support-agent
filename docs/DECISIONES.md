# Decisiones técnicas

## Etapa 1 — Setup

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **uv** como gestor | Un solo binario para versión de Python + venv + dependencias + lockfile; muy rápido y reproducible (`uv.lock`). | pip + venv (manual, sin lockfile), Poetry (más lento, no gestiona Python), conda (pesado, orientado a data science). |
| **Python 3.12 gestionado por uv** (no el 3.14 del sistema) | El plan pide 3.12; el ecosistema de IA (SDKs, pgvector, MCP) está más probado en 3.12. uv lo instala por proyecto sin tocar el Python del sistema. | Usar 3.14 del sistema (riesgo de incompatibilidades con librerías). |
| **src layout** (`src/erp_support_agent/`) | Obliga a importar el paquete instalado; evita que los tests pasen "por casualidad" importando archivos del directorio actual. | Flat layout (`erp_support_agent/` en la raíz). |
| **pydantic-settings** para la config | Valida tipos al arrancar (falla rápido si `ENVIRONMENT=staging`), lee `.env` y variables de entorno con la misma clase. Base de la capa de proveedores intercambiable. | `os.getenv` suelto (sin tipos ni validación), python-dotenv solo. |
| **`SecretStr`** para claves | Evita filtrar claves en logs, trazas o `print`. Hay que pedir el valor explícitamente. | `str` normal. |
| **`get_settings()` con `lru_cache` + `Depends`** | Se lee el `.env` una sola vez y en tests se reemplaza con `dependency_overrides`, sin variables globales difíciles de cambiar. | Una variable global `settings = Settings()` importada en todos lados (difícil de sobreescribir en tests). |
| **`/health` sin dependencias externas** | Es un *liveness check*: si consultara la DB o el LLM, una caída externa haría que el orquestador reinicie un proceso sano. Más adelante se puede agregar un `/ready` (readiness). | Health check que consulta todo. |
| **Modelo de respuesta (`HealthResponse`)** | Contrato explícito, validado y documentado automáticamente en `/docs`. | Devolver un `dict` suelto. |
| **Tests con `Settings(_env_file=None)`** | Los tests no dependen del `.env` del desarrollador → mismos resultados en cualquier máquina y en CI. | Leer el `.env` real en tests. |
| **`httpx` en vez de `httpx2`** | Starlette sugiere `httpx2` por un warning, pero no instalamos un paquete sin verificarlo (riesgo de supply chain). El warning es solo de deprecación. Pendiente revisar. | Instalar `httpx2` en el momento. |
| **Repo git propio en `erp-support-agent/`** | `C:\Users\Ivan` ya era un repo git; el proyecto necesita su propio historial limpio. | Usar el repo del home. |

## Etapa 2 — Datos ficticios

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **Proyecto Supabase nuevo y dedicado** | Aislar datos: las credenciales del agente no deben poder leer tablas de otro sistema. Evitamos borrar un proyecto viejo con 53 tablas sin verificar su contenido. | Reciclar un proyecto existente. |
| **Datos estructurados → tools (SQL); no estructurados → RAG** | El stock o el estado de un pedido tienen una respuesta exacta y cambiante; un RAG podría devolver un dato viejo o inventado. Las políticas son texto y se buscan por significado. | Meter todo en el RAG (incluido el stock) o todo en SQL. |
| **`stock` y `productos_sobre_pedido` en tablas separadas** | Son situaciones distintas con atributos distintos (depósito vs. proveedor/plazo). Habilita el fallback de `consultar_stock`. | Una columna booleana en `productos`. |
| **Código de negocio único además del id** | El usuario y el LLM hablan en `PED-2026-0003`, no en ids. | Exponer el id interno. |
| **`text` + `CHECK` en vez de `enum`** | Agregar un valor nuevo es un `alter` simple; mismo efecto de validación. | Tipos `enum` de Postgres. |
| **RLS activado + `revoke` a `anon`/`authenticated`; desmarcar "Grant API access"** | Defensa en profundidad: la Data API pública no ve estas tablas. El backend se conectará con credenciales de servidor. | Dejar la configuración por defecto. |
| **Seed con casos borde diseñados** | Cada dato prueba un comportamiento del agente (agotado, ambigüedad, fuera de plazo) y servirá para los evals de la etapa 8. | Datos aleatorios o generados (Faker). |
| **Seed transaccional y re-ejecutable** (`begin/commit`, `truncate ... restart identity`) | Nunca queda a medio cargar y siempre deja la base igual. | Inserts sueltos. |
| **FKs resueltas por código** (`join productos on sku`) | No depende del orden de inserción ni de ids hardcodeados. | `producto_id = 3` a mano. |
| **`total` calculado desde los items** | Imposible que quede inconsistente. | Escribir el total a mano. |
| **Emails `@example.com`, marcas y CUITs inventados** | Regla de datos 100 % ficticios; `example.com` está reservado (RFC 2606). Hay un test que lo verifica. | Datos "parecidos a reales". |
| **Manuales con front matter y secciones `##`** | Los metadatos permiten citar la fuente (documento + versión) y las secciones son el corte natural para el chunking. | Texto plano sin estructura. |
| **Manuales coherentes con la base de datos** | Ej.: garantía "según la ficha del producto" → `garantia_meses`; cambio de dirección en `en_preparacion` requiere supervisor → `TCK-0006`. Permite preguntas que combinan RAG + tools. | Manuales genéricos sin relación con los datos. |
| **Manuales en `data/manuales/`, no en `docs/`** | `docs/` es documentación del proyecto; `data/` es contenido que consume el sistema. | Mezclarlos. |
