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
