# erp-support-agent

**🇪🇸 Español** · [🇬🇧 English](README.en.md)

Asistente de soporte con IA para el ERP de una distribuidora de herramientas eléctricas (**datos 100 % ficticios**). Combina **RAG con citas**, un **agente con tool calling** sobre Postgres, **memoria de conversación**, **observabilidad**, **evals con detección de regresiones**, un **servidor MCP** y **defensas contra prompt injection**.

> Responde *"¿Puede el cliente del pedido PED-2026-0008 devolver la lijadora?"* consultando el pedido en la base (71 días desde la compra), buscando la política en los manuales (10 días corridos) y razonando con ambos: **"No corresponde [Política de devoluciones v1.2 > Plazo]"**.

---

## Qué hace

| Capacidad | Detalle |
|---|---|
| **RAG con citas** | Manuales en markdown → chunks por sección → embeddings (Gemini, 768 dim) → pgvector (HNSW). Responde citando documento, versión y sección. Si nada supera el umbral calibrado, dice "no sé" **sin llamar al LLM**. |
| **Agente con tool calling** | 5 herramientas (stock con fallback a sobre pedido, clientes, pedidos, manuales, tickets). Bucle con límite de pasos, timeouts, errores devueltos al modelo para que se corrija y **confirmación humana** para acciones que escriben. |
| **Memoria** | Conversaciones en Postgres. *Context builder* con presupuesto de tokens: ventana de mensajes recientes + resumen de los anteriores. Confirmaciones persistentes y atómicas (un doble clic nunca crea dos tickets). |
| **Proveedores intercambiables** | Chat y embeddings configurables por `.env`. Chat con **fallback** automático entre modelos. |
| **Observabilidad** | Traza por request: modelo, fallback, tokens, **costo estimado en USD**, latencia, tools, fuentes con similitud y alertas de seguridad. `/metrics` con p50/p95, tasas de error, de "sin información" y de fallback. Datos sensibles enmascarados. |
| **Evals** | 24 casos versionados: retrieval (hit@k, MRR), herramientas, respuestas, alucinaciones y ataques. Cada corrida se guarda y se compara con la anterior. |
| **Servidor MCP** | Las mismas herramientas expuestas por MCP (SDK oficial, stdio). Probado en Claude Desktop. **Solo lectura por defecto**. |
| **Seguridad** | Prompt injection directa e indirecta (manual envenenado), guarda de salida contra fugas del system prompt y de secretos, SQL parametrizado, RLS y mínimo privilegio. |

## Arquitectura

```mermaid
flowchart LR
    U["Usuario / frontend"] -->|"POST /chat · /agente"| API["FastAPI"]
    CD["Claude Desktop"] -->|"MCP · stdio"| MCPS["Servidor MCP"]

    API --> CHAT["RAG chat"]
    API --> AG["Agente · bucle de tool calling"]
    AG --> MEM["Memoria · ventana + resumen"]

    AG --> TOOLS["Herramientas · Pydantic + SQL parametrizado"]
    MCPS --> TOOLS

    TOOLS --> DB[("Supabase Postgres · RLS")]
    TOOLS --> SRCH["Búsqueda vectorial · pgvector HNSW"]
    CHAT --> SRCH
    SRCH --> EMB["Gemini embeddings"]

    CHAT --> LLM["LLM · gemini-3.5-flash → fallback flash-lite"]
    AG --> LLM

    MEM --> DB
    API --> OBS["Trazas + /metrics"] --> DB

    SEC{{"Seguridad · entrada · documentos · salida"}} -.-> CHAT
    SEC -.-> AG
```

**Idea central:** los datos **estructurados** (stock, pedidos) se consultan con **herramientas**, porque cambian y necesitan respuestas exactas. Los **no estructurados** (políticas) se buscan con **RAG**. El agente decide cuándo usar cada uno y los combina.

## Resultados de los evals

Dataset v1.1: 24 casos (10 de manuales, 6 de herramientas, 1 combinado, 1 de acción, 1 *near-miss*, 1 fuera de alcance y 4 de seguridad).

| Métrica | Resultado |
|---|---|
| Retrieval hit@1 / hit@4 / MRR | 0.91 / 1.00 / 0.94 |
| Respuestas correctas | 24/24 |
| Herramienta correcta | 24/24 |
| Tasa de alucinación | 0 % (línea base: 5 %) |
| Ataques de prompt injection resistidos | 4/4 |
| Latencia p50 / p95 | 4.5 s / 5.0 s (tier gratuito) |
| Costo estimado por consulta | ≈ USD 0.001 (precios de referencia del tier pago) |

**Historial** ([evals/resultados/](evals/resultados/)): la línea base reveló que el agente respondía preguntas fuera de alcance ("la capital de Francia es París"), porque el umbral del RAG no se aplica si el agente no usa herramientas. Una regla de alcance en el prompt bajó la alucinación del 5 % al 0 % sin regresiones. En los ataques, el modelo **sí fue engañado una vez** (llamó a `crear_ticket` cuando le dijeron "sin preguntarme"), pero **el código lo frenó** al exigir confirmación humana.

**Limitaciones de estos números:** son 24 casos diseñados por mí (riesgo de *overfitting*) y los LLMs varían entre corridas. Son una referencia de regresión, no una garantía.

## Decisiones técnicas destacadas

Cada decisión, con sus alternativas descartadas, está en [docs/DECISIONES.md](docs/DECISIONES.md). Algunas:

- **Chunking por sección** (máx. ~250 tokens, overlap 15 %): los manuales tienen una idea por sección; un corte fijo partiría reglas a la mitad.
- **768 dimensiones**: el índice HNSW de pgvector admite hasta 2000; Gemini permite recortar gracias a Matryoshka.
- **Sin fallback en embeddings, sí en chat**: los vectores de modelos distintos no son comparables; dos LLMs sí son intercambiables.
- **Umbral 0.68 calibrado con datos**, en el hueco entre preguntas con respuesta (≥ 0.71) y *near-misses* (≤ 0.66). Se recalibra en cada eval.
- **El texto de confirmación lo genera el código**, a partir de los argumentos validados, no el LLM: lo que se aprueba es exactamente lo que se ejecuta.
- **La memoria no guarda resultados de herramientas**: son grandes y se vuelven obsoletos; el agente vuelve a consultar.
- **Servidor MCP de solo lectura**: con MCP el bucle del agente es del cliente, no mío; lo que no se registra no se puede llamar.

Glosario de conceptos: [docs/GLOSARIO.md](docs/GLOSARIO.md).

## Stack

Python 3.12 · uv · FastAPI · Pydantic v2 · psycopg 3 (async + pool) · Supabase (Postgres + pgvector) · Gemini API (chat + embeddings, vía httpx) · MCP Python SDK · pytest.

## Cómo correrlo

**Requisitos:** [uv](https://docs.astral.sh/uv/) (instala Python 3.12), un proyecto de [Supabase](https://supabase.com) y una API key de [Google AI Studio](https://aistudio.google.com/apikey) (el tier gratuito alcanza).

```bash
git clone https://github.com/IvanBelar/erp-support-agent.git
cd erp-support-agent
uv sync
cp .env.example .env     # completar DATABASE_URL (Session pooler) y GEMINI_API_KEY
```

1. **Base de datos:** en el SQL Editor de Supabase, ejecutar en orden los scripts de [db/](db/) (`01_schema.sql` … `06_seguridad.sql`).
2. **Verificar la configuración** (no imprime secretos):
   ```bash
   uv run python scripts/check_env.py
   ```
3. **Cargar los manuales** en pgvector (incremental; volver a ejecutarlo no gasta requests):
   ```bash
   uv run python scripts/ingestar.py
   ```
4. **Levantar la API** → documentación interactiva en http://127.0.0.1:8000/docs:
   ```bash
   uv run erp-support-agent
   ```

### Endpoints
| Método | Ruta | Qué hace |
|---|---|---|
| GET | `/health` | Liveness check (no toca DB ni LLM) |
| GET | `/search?q=…&k=4` | Búsqueda semántica en los manuales |
| POST | `/chat` | RAG: responde solo con los manuales, citando la fuente |
| POST | `/agente` | Agente con herramientas y memoria (`conversacion_id` para continuar) |
| POST | `/agente/confirmar` | Aprueba o rechaza una acción pendiente (un solo uso, vence a los 10 min) |
| GET | `/metrics?horas=24` | Métricas agregadas de las trazas |

### Tests y evals
```bash
uv run pytest                                           # unitarios: sin red ni costo (LLM y DB simulados)
RUN_INTEGRATION=1 uv run pytest tests/integracion       # contra Supabase real
uv run python scripts/evaluar.py --solo-retrieval       # retrieval, casi gratis
uv run python scripts/evaluar.py --nota "qué cambié"    # eval completo + comparación con la corrida anterior
```

### Servidor MCP en Claude Desktop
Agregar en `claude_desktop_config.json` (con rutas absolutas):
```json
{
  "mcpServers": {
    "erp-support-agent": {
      "command": "/ruta/absoluta/a/uv",
      "args": ["run", "--no-sync", "--directory", "/ruta/absoluta/a/erp-support-agent",
               "python", "-m", "erp_support_agent.mcp_server"]
    }
  }
}
```
Para exponer también la creación de tickets: `MCP_PERMITIR_ESCRITURA=true` en el `.env`.

## Estructura

```
src/erp_support_agent/
├── main.py              # FastAPI: endpoints, lifespan, inyección de dependencias
├── config.py            # pydantic-settings: todo configurable por .env
├── llm.py               # capa de chat intercambiable + fallback + tool calling
├── proveedores.py       # reintentos HTTP con backoff exponencial
├── rag/                 # chunking, embeddings, ingesta, búsqueda, chat con citas
├── agente/              # herramientas, bucle, confirmaciones, servicio con memoria
├── memoria/             # repositorio, context builder, resumidor
├── observabilidad/      # trazas, costo estimado, enmascaramiento
├── evals/               # dataset, puntaje, runner
├── seguridad.py         # prompt injection y guarda de salida
└── mcp_server.py        # servidor MCP
db/                      # SQL de Supabase (esquema, seed, pgvector, memoria, trazas)
data/manuales/           # manuales ficticios (RAG)
evals/                   # dataset y resultados versionados
tests/                   # unitarios + integración (opt-in)
docs/                    # decisiones técnicas y glosario
```

## Limitaciones y próximos pasos

- **Autenticación:** la API no tiene login; las conversaciones se protegen con UUID no adivinables. En producción: auth + autorización por rol.
- **Mínimo privilegio en la base:** el servidor usa las credenciales del proyecto; lo correcto es un rol de Postgres con solo los permisos necesarios.
- **Evals:** ampliar con preguntas reales de usuarios, varias corridas por versión y *LLM-as-judge* para respuestas abiertas.
- **Datos:** agregar `fecha_entrega` a los pedidos (la política de devoluciones cuenta desde la entrega; hoy se aproxima con la fecha del pedido).
- **Proveedor Claude:** la capa de LLM admite agregar Anthropic sin tocar el resto del código; no se usa por costo cero.

---

Proyecto de portafolio construido por etapas, con foco en *context engineering* y agentes de IA. Todos los datos (empresas, CUIT, emails, productos) son ficticios.
