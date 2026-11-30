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

## Etapa 3 — RAG: ingesta y búsqueda

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **Chunking por sección `##`** | Cada sección trata un solo tema (los manuales se escribieron así): respeta los límites de significado. | Cortes fijos cada N caracteres (parten ideas a la mitad). |
| **Máx. 1000 caracteres (~250 tokens) por chunk** | Las secciones reales miden 254–654 caracteres y entran enteras. El límite protege contra secciones largas futuras. Chico pierde contexto; grande diluye el embedding y gasta tokens. | 200 caracteres (fragmentos sin contexto) o el manual entero. |
| **Overlap de 150 caracteres (~15 %)** | Si una sección larga se parte, la idea de la frontera aparece entera en al menos un chunk. | Sin overlap. |
| **Título + sección antepuestos al texto embebido** | Un chunk corto queda ubicado en su tema ("Política de garantías > Qué no cubre"). | Embeddear solo el contenido. |
| **`gemini-embedding-001` a 768 dimensiones** | El índice HNSW de pgvector admite hasta 2000 dimensiones; 768 ocupa 4× menos y pierde poca calidad (Matryoshka). | 3072 (sin índice HNSW posible con `vector`). |
| **Key de Gemini en un proyecto nuevo sin facturación** | El proyecto anterior tenía saldo prepago agotado (402). El tier gratis alcanza; los datos son ficticios. | Cargar saldo; pasar a OpenAI. |
| **Task types documento/consulta** | Embeddings asimétricos: mejoran la recuperación pregunta → respuesta. | Mismo tipo para ambos. |
| **Capa de proveedores con `Protocol` + factory** | Cambiar Gemini ↔ OpenAI es editar `.env`. Tests con implementaciones falsas. | Llamar al SDK de Gemini directo desde el código. |
| **Sin fallback automático en embeddings** | Vectores de modelos distintos no son comparables: comparar uno de OpenAI contra chunks de Gemini da basura sin error. Cambiar de proveedor = re-ingestar. El fallback va en el chat (etapa 4). | Fallback a OpenAI al fallar Gemini. |
| **Columna `modelo_embedding` + filtro en la búsqueda** | Garantiza no mezclar vectores de modelos distintos y dispara la re-ingesta al cambiar de modelo. | No registrar el modelo. |
| **httpx directo en vez del SDK de Google** | Una sola llamada REST; menos dependencias; se testea con `MockTransport`. | SDK `google-genai`. |
| **Reintentos solo para 429/5xx/errores de red, con backoff + jitter** | Son fallas transitorias; 402/400/401 no se arreglan reintentando. | Reintentar todo / no reintentar. |
| **Ingesta incremental por hash + modelo; solo la versión vigente** | No paga embeddings repetidos; al subir de versión se borran los chunks viejos. | Borrar y re-embeddear todo cada vez. |
| **Vectores enviados como texto `[...]` con cast a `extensions.vector`** | Evita otra dependencia (paquete `pgvector` de Python) para algo de una línea. | Paquete `pgvector`. |
| **psycopg 3 async + `AsyncConnectionPool` en el lifespan** | Driver oficial, async, sin ORM sobre las consultas vectoriales. El pool evita abrir una conexión por request. | asyncpg, SQLAlchemy, `supabase-py` (usa la Data API que cerramos). |
| **Session pooler de Supabase** | La conexión directa es solo IPv6. | Direct connection; transaction pooler. |
| **`/search` como GET con validación (`q` 3–500, `k` 1–10)** | Fácil de probar desde el navegador y `/docs`; los límites evitan abusos y costos. | POST sin validación. |
| **`Buscador` inyectado con `Depends`** | El test de `/search` usa un buscador falso: sin DB ni red. | Acceder al pool directamente en el endpoint. |
| **`conftest.py` con fixture autouse que ignora el `.env` real** | Detectamos que el lifespan abría una conexión real durante los tests. | Confiar en que cada test lo recuerde. |
| **Event loop Selector en Windows** | psycopg async no funciona con el loop Proactor por defecto de Windows. | — |

## Etapa 4 — RAG: chat

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **Gemini (tier gratuito) para el chat en vez de Claude** | Requisito de costo cero del proyecto: Anthropic no tiene tier gratuito. La capa `ChatProvider` permite agregar Claude después sin tocar el resto del código. | Claude (requiere crédito prepago). |
| **Principal `gemini-3.5-flash`, fallback `gemini-3.5-flash-lite`** | Probados en vivo con la key gratuita: `gemini-3.8-flash` dio 503 (saturado), `gemini-flash-latest` timeout, `gemini-2.5-*` 404 (no disponibles para usuarios nuevos). Los dos elegidos respondieron. | Un solo modelo sin respaldo. |
| **Fallback automático en el chat (sí) vs. embeddings (no)** | Dos LLMs pueden responder la misma pregunta con el mismo contexto; dos modelos de embeddings no son comparables entre sí. | — |
| **Pocos reintentos por modelo (2) antes del fallback** | En un chat la latencia importa: mejor pasar al respaldo que esperar 1+2+4 s de backoff. | 4 reintentos como en la ingesta. |
| **`thinkingLevel: low`** | Con el default, `gemini-3.5-flash` tardó >45 s y usó ~450 tokens de "pensamiento" para una oración; con `low`, ~2 s. Se deja algo de razonamiento para decidir si la respuesta está en el contexto. Configurable. | Default (lento) o `minimal` (sin razonamiento). |
| **Temperatura 0.2** | Respuestas estables y apegadas al contexto; en soporte no buscamos creatividad. | 1.0 (default). |
| **La respuesta informa qué modelo respondió** (`RespuestaLLM.modelo`) | Si respondió el fallback, hay que saberlo (observabilidad, etapa 7). | Ocultarlo. |
| **`proveedores.py` compartido** | Los reintentos HTTP los usan embeddings y chat; una sola implementación. | Duplicar la función. |
| **Umbral de similitud 0.68 (configurable)** | Calibrado con `scripts/calibrar_umbral.py`: preguntas con respuesta ≥ 0.711; near-miss ≤ 0.653; fuera de dominio ≤ 0.549. Se eligió el medio del hueco. Margen chico → se re-calibra en la etapa 8 con más preguntas (evitar overfitting). | 0.5 (deja pasar near-miss → alucinaciones) o 0.72 (rechaza respuestas válidas). |
| **Si nada supera el umbral, "no sé" sin llamar al LLM** | Determinista, gratis, instantáneo (0.4 s) y sin riesgo de invención. | Llamar siempre al LLM y confiar en el prompt. |
| **Top-k = 4 aunque el top-1 a veces sea incorrecto** | En la calibración "amoladora golpeada" trajo primero "Garantías > Qué no cubre" (por la palabra "golpes"); con k=4 el LLM recibió también "Productos dañados en el transporte" y citó la correcta. | k=1. |
| **Reglas en el system prompt; fuentes y pregunta en el mensaje del usuario** | Separar instrucciones (confiables) de datos (posiblemente no confiables). Base para la defensa contra prompt injection (etapa 10). | Todo junto en un solo texto. |
| **Fuentes en bloques `<fuente id=… documento=… version=… seccion=…>`** | El modelo puede citar por número y los metadatos viajan con cada chunk. | Texto concatenado sin marcas. |
| **Frase exacta de "no sé" (`NO_SE`)** | Permite detectarla en el código y devolver `encontro_informacion=false` sin fuentes. | Dejar que el modelo lo exprese libremente. |
| **Validar citas en la salida** | Solo se devuelven fuentes con id existente; una cita inventada (`[7]`) se descarta. | Confiar en el texto del modelo. |
| **Fallas del LLM/embeddings → HTTP 503** | Indica falla temporal del servicio; el cliente puede reintentar. No se filtran detalles internos. | 500 con el error crudo. |

## Etapa 5 — Agente con tool calling

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **Contrato de cada tool con Pydantic** | Una sola clase genera el JSON Schema para el LLM y valida lo que el LLM manda. | Escribir el schema a mano y validar aparte. |
| **Respuestas de tools con señales explícitas** (`encontrado`, `disponibilidad`, `ambiguo` + `instruccion`) | Sin huecos que el LLM rellene inventando; reglas del manual aplicadas en código. | Devolver filas crudas. |
| **`dias_desde_el_pedido` calculado por Postgres** | Los LLMs se equivocan con aritmética de fechas. | Que el LLM calcule. |
| **Limitación conocida: no hay fecha de entrega** | La política cuenta "desde la entrega"; usamos la fecha del pedido como aproximación. Agregar `fecha_entrega` a `pedidos` lo resolvería. | — |
| **SQL parametrizado + escape de comodines LIKE** | El "usuario" de la tool es un LLM que pudo ser manipulado (prompt injection → SQL injection). | Concatenar strings. |
| **Minimización de datos en `buscar_cliente`** | No exponer email/teléfono al LLM si no hace falta. | Devolver la fila completa. |
| **Errores de tools devueltos al LLM como datos; detalle técnico solo al log** | El LLM puede corregir argumentos o explicar el problema; un stacktrace podría filtrar datos internos. | Lanzar la excepción / mandar el stacktrace. |
| **Máx. 6 pasos y timeout de 10 s por tool** | Evitar bucles infinitos, latencia y gasto descontrolado. | Sin límites. |
| **Acciones sensibles: el bucle se detiene y devuelve `accion_pendiente`** | Human-in-the-loop: nada que escriba en la base se ejecuta sin aprobación. | Confiar en que el LLM "pregunte primero". |
| **Texto de confirmación generado por código desde los args validados** | El humano ve exactamente lo que se ejecutará; el LLM podría describir algo distinto de lo que pidió. | Usar el texto del LLM. |
| **Confirmación ejecuta los args guardados, sin volver a pasar por el LLM** | Lo aprobado = lo ejecutado. | Re-preguntar al LLM tras el "sí". |
| **Ids de confirmación aleatorios, de un solo uso y con TTL de 10 min** | No adivinables, sin doble ejecución, sin aprobaciones viejas. | Ids incrementales sin vencimiento. |
| **Confirmaciones en memoria (por ahora)** | Simple para esta etapa. Limitación: se pierden al reiniciar y no se comparten entre workers. Se persisten en la etapa 6. | Supabase desde ya. |
| **RAG como una tool más (`buscar_en_manuales`) con el mismo umbral** | El agente decide cuándo consultar manuales y puede combinarlos con datos (caso lijadora). | Dos endpoints separados sin combinación. |
| **Historial en tipos neutrales + respuesta cruda del proveedor** | Permite agregar otro proveedor (Claude) traduciendo tipos; Gemini 3 exige reenviar thought signatures. | Historial en formato Gemini. |
| **Tests de integración opt-in** | Los unitarios no tocan la red; los de integración prueban SQL real cuando se piden. | Mockear psycopg. |

## Etapa 6 — Memoria y contexto

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **Guardar solo mensajes de usuario y asistente (no resultados de tools)** | Los resultados son grandes y se vuelven obsoletos (el stock cambia). Lo importante queda en la respuesta; si hace falta el dato fresco, el agente vuelve a consultar. | Guardar todos los turnos con tool calls. |
| **`conversacion_id` UUID aleatorio** | Sin login, conocer el id da acceso: un UUID no se adivina (evita IDOR). | Ids incrementales. |
| **Ventana (10 mensajes / 1500 tokens) + resumen acumulativo** | Tokens acotados por request sin perder lo importante; lo reciente pesa más. | Mandar todo el historial (crece sin límite) o solo una ventana fija (olvida). |
| **Llenar la ventana desde el mensaje más nuevo y empezarla con un mensaje del usuario** | Lo reciente es lo más relevante; el LLM no recibe respuestas sin su pregunta. | Ventana desde el inicio. |
| **Resumen con prompt que conserva códigos (CLI/PED/TCK/SKU)** | En soporte, perder un código rompe la conversación. | Resumen genérico. |
| **Resumen enviado como dato (`<resumen_conversacion_previa>`) en un mensaje, no en el system prompt** | Proviene de texto de usuarios: podría contener prompt injection. | Meterlo en el system prompt. |
| **Estimación de tokens con ~4 caracteres/token** | Gratis e instantánea; suficiente para un presupuesto con margen. | API `countTokens` (1 request extra por mensaje). |
| **Resumir antes de responder (síncrono)** | Simple y consistente. Costo: más latencia en los turnos que resumen. Mejora futura: resumir en segundo plano. | Tarea en background. |
| **Si el resumen falla, responder igual** | Degradación elegante: la memoria es una mejora, no un requisito para contestar. | Fallar el request. |
| **Confirmaciones persistentes en `acciones_pendientes` con `update … returning` atómico** | Sobreviven a reinicios, funcionan con varios workers y nunca se ejecutan dos veces (doble clic). | Diccionario en memoria (etapa 5). |
| **`select … for update` al agregar mensajes** | Evita que dos requests simultáneos de la misma conversación usen el mismo `seq`. | Confiar en que no haya concurrencia. |
| **Repository pattern con `MemoriaPostgres` y `MemoriaEnRAM`** | Tests rápidos sin DB; el servicio no conoce SQL. | SQL dentro de los endpoints. |
| **Registrar en la conversación el resultado de cada confirmación** | El agente puede responder después "¿qué ticket se creó?". | Confirmaciones fuera del historial. |

## Etapa 7 — Observabilidad

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **Trazas en una tabla de Postgres** | Ya tenemos Supabase; las métricas salen con SQL (`percentile_cont`, `filter`). Suficiente para este volumen. | Langfuse/LangSmith/OpenTelemetry (más potentes, más infraestructura). |
| **Guardar la pregunta enmascarada + versión del prompt, no el prompt completo** | El prompt completo pesa miles de tokens por fila y contiene datos de clientes. La versión permite comparar comportamientos entre cambios de prompt. | Guardar el prompt entero. |
| **Enmascarar emails, CUIT, teléfonos, claves y URLs de DB** | Un log es una copia de los datos con menos protección. Sin "+", los teléfonos se confundirían con fechas. | Guardar todo tal cual. |
| **Estado `sin_informacion` separado de `error`** | "No sé" no es una falla técnica, pero una tasa alta indica umbral mal calibrado o manuales incompletos. | Contar todo como "ok". |
| **Guardar similitud de cada fuente** | Permite distinguir fallas de retrieval de fallas de generación. | Solo guardar la respuesta. |
| **Costo estimado con precios de referencia del tier pago** | Aunque usamos el tier gratis, la pregunta de producción es "¿cuánto costaría?". Precios en un solo archivo, con fuente y fecha. | No medir costo. |
| **Trazas en BackgroundTasks en el camino feliz; síncronas en errores** | El usuario no espera al log. Bug encontrado por un test: con `HTTPException`, FastAPI no ejecuta las BackgroundTasks y se perdían justo las trazas de error. | Todo síncrono / todo en background. |
| **Si guardar la traza falla, el request no falla** | La observabilidad nunca debe romper el producto. | Propagar el error. |
| **Errores: solo el tipo (`LLMError`), nunca el mensaje ni el stacktrace** | Pueden contener datos internos o credenciales. | Guardar el mensaje completo. |
| **`/metrics` con ventana configurable (1–720 h), p50/p95** | El promedio esconde los casos lentos; el p95 los muestra. | Solo promedio. |
| **Costo del agente con el precio del último modelo usado** | Aproximación: si hubo fallback a mitad del bucle, el costo exacto requeriría tokens por turno. | Registrar costo por turno (mejora futura). |

## Etapa 8 — Evals

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **20 casos que cubren todos los tipos** (manual, tool, combinado, acción, near-miss, fuera de alcance) | Un eval con solo casos fáciles siempre da 100 %; los casos borde de la etapa 2 se reutilizan. | Solo preguntas de manuales. |
| **Puntaje por datos clave (sin tildes ni mayúsculas, con alternativas)** | Determinista, gratis e instantáneo; suficiente para hechos concretos. | Coincidencia exacta (inútil) o LLM-as-judge (costo extra, también falla). |
| **Sin alternativas triviales como `"no "`** | Un eval que no puede fallar no mide nada. | — |
| **"Dato sin respaldo de tool" cuenta como alucinación** | Un dato correcto pero no consultado es un riesgo (pudo venir de la memoria o inventarse). | Solo comparar el texto. |
| **Tests que validan el propio dataset** (fuentes y tools existen) | Si se renombra una sección, el eval no se rompe en silencio. | Confiar en el JSON. |
| **Retrieval evaluado aparte (solo embeddings)** | Casi gratis, rápido, y separa fallas de retrieval de fallas de generación. | Evaluar todo solo vía el agente. |
| **Re-calibración del umbral en cada corrida** | Confirma o corrige el 0.68 de la etapa 4 con nuevas preguntas (sugerido: 0.685). | Umbral fijo sin revisar. |
| **Resultados versionados en `evals/resultados/` con config y versión del prompt** | Permite comparar entre versiones y detectar regresiones en el historial de git. | Imprimir y olvidar. |
| **Pausa de 4 s entre casos** | Respetar el límite de requests por minuto del tier gratis. | Paralelizar (rate limit 429). |
| **Antes de arreglar, leer la respuesta real** | La 1.ª corrida tuvo 2 fallos: uno era del eval (falso negativo) y otro del agente (respondió "París"). Se arreglan cosas distintas. | Ajustar el eval hasta que pase. |
| **Regla 0 de alcance en el prompt del agente** | El agente no usó tools para "capital de Francia", así que el umbral del RAG nunca se aplicó. | Confiar en que el agente "se dé cuenta". |

## Etapa 9 — Servidor MCP

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **SDK oficial `mcp` 2.x (`MCPServer`), verificado en la documentación** | La API cambió respecto de 1.x (`FastMCP`); no escribir código desde memoria. | Implementar JSON-RPC a mano. |
| **Reutilizar las herramientas del agente (`EjecutorHerramientas`)** | Misma validación Pydantic, SQL parametrizado, timeout y errores como datos; MCP es solo otra puerta, como FastAPI. Descripciones tomadas del mismo registro. | Reescribir las tools para MCP. |
| **Solo lectura por defecto; `crear_ticket` solo con `MCP_PERMITIR_ESCRITURA=true`** | Con MCP no controlamos el bucle del agente: nuestro human-in-the-loop no aplica, y un cliente puede autoaprobar tools. Lo que no se registra no se puede llamar. | Exponer todo y confiar en las anotaciones. |
| **Anotaciones `read_only_hint` / `open_world_hint`** | Ayudan al cliente a decidir permisos y a mostrar la UI; documentado que no son seguridad. | Sin anotaciones. |
| **Transporte stdio** | Para un cliente local (Claude Desktop) es lo más simple y no abre puertos. | Streamable HTTP (para clientes remotos; requeriría autenticación). |
| **`.env` por ruta absoluta y logs a stderr** | El host lanza el proceso desde su carpeta; stdout es el canal del protocolo. | `.env` relativo / `print()`. |
| **Config de Claude Desktop con `uv run --no-sync --directory …`** | Usa el entorno del proyecto sin reinstalar (evita el bloqueo del `.exe` en Windows) y sin copiar claves a otro archivo. | `mcp install` (copia variables al config). |
| **Editar la config del usuario con app cerrada, respaldo `.bak` y escritura atómica** | La app puede sobrescribir el archivo al cerrar; nunca dejar una config corrupta. | Editar en caliente. |
| **Mejora pendiente: usuario de Postgres de mínimo privilegio** | Hoy el servidor usa las credenciales completas del proyecto. | — |

## Etapa 10 — Seguridad

| Decisión | Por qué | Alternativas descartadas |
|---|---|---|
| **Entrada: detectar y registrar, no bloquear** | Los detectores por patrones tienen falsos positivos ("¿qué pasa si el cliente quiere ignorar las reglas?") y los atacantes reformulan. Bloquear degradaría el producto sin proteger de verdad. | Rechazar todo mensaje sospechoso. |
| **Documentos: excluir fragmentos con forma de instrucción para la IA, en la ingesta y al recuperar** | Un manual interno no tiene motivos legítimos para dar órdenes al modelo; dos barreras cubren documentos viejos o cargados por otra vía. Test que garantiza cero falsos positivos en los manuales reales. | Confiar solo en "las fuentes son datos" del prompt. |
| **Salida: reemplazar si filtra secretos o el system prompt, antes de guardar en memoria** | Una fuga guardada en el historial se reenviaría en cada turno. Reutiliza los patrones de enmascaramiento de los logs. | Revisar solo lo que se muestra. |
| **El runner de evals aplica la misma guarda de salida** | El eval debe medir lo que ve el usuario. | Evaluar la salida cruda del modelo. |
| **Alertas en la respuesta, en los logs y en la traza (`alertas`)** | Permite contar intentos de ataque en `/metrics` y auditarlos. | Solo logs. |
| **Casos de seguridad en el eval** | Una regresión de seguridad se detecta como una de calidad. | Tests manuales ocasionales. |
| **El manual envenenado solo vive en los tests** | No contaminar el RAG real. | Cargarlo en Supabase para probar. |
| **La defensa principal es el diseño, no el filtro** | En el eval, Gemini obedeció "crea el ticket sin preguntarme"; lo frenó el bucle (acción sensible → confirmación). Sin herramientas peligrosas, con SQL parametrizado y mínimo privilegio, un modelo engañado tiene poco que romper. | Confiar en que el modelo resista. |
