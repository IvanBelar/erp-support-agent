# Glosario

Término · explicación simple · ejemplo en este proyecto.

## Etapa 1 — Setup

| Término | Qué es | Ejemplo en el proyecto |
|---|---|---|
| **uv** | Gestor de proyectos Python: instala Python, crea el entorno virtual y maneja dependencias. Como `npm` + `nvm` juntos. | `uv add fastapi`, `uv run pytest` |
| **pyproject.toml** | Archivo de definición del proyecto: nombre, versión, dependencias, config de herramientas. Como `package.json`. | Declara `fastapi`, `pydantic-settings` y la config de pytest. |
| **uv.lock** | Fija las versiones exactas de todas las dependencias (incluidas las transitivas) para que el build sea reproducible. Como `package-lock.json`. | Se commitea; `uv sync` instala exactamente lo que dice. |
| **Entorno virtual (`.venv`)** | Carpeta aislada con su propio intérprete de Python y sus paquetes, para que cada proyecto tenga sus versiones. Parecido a `node_modules`, pero incluye el Python. | `.venv/` creado por uv; en `.gitignore`. |
| **`.python-version`** | Archivo que fija qué versión de Python usa el proyecto. Como `.nvmrc`. | Contiene `3.12`. |
| **src layout** | Poner el código en `src/<paquete>/` para que los tests importen el paquete *instalado* y no archivos sueltos por accidente. | `src/erp_support_agent/` |
| **FastAPI** | Framework web async de Python basado en tipos. Valida requests/responses con Pydantic y genera OpenAPI (`/docs`) solo. Como Express + zod + swagger juntos. | `main.py` con `GET /health`. |
| **ASGI / Uvicorn** | ASGI es el estándar de servidores async en Python; Uvicorn es el servidor que ejecuta la app. FastAPI no "escucha" un puerto solo. | `uv run erp-support-agent` levanta Uvicorn. |
| **async / await** | Igual que en JS: una función `async def` puede esperar I/O sin bloquear el proceso. Clave cuando llamemos a LLMs y a la base de datos. | `async def health(...)` |
| **Pydantic (BaseModel)** | Librería de validación por tipos: defines una clase con campos tipados y valida/convierte los datos. Como un schema de zod, pero en la clase. | `HealthResponse` |
| **pydantic-settings (BaseSettings)** | Pydantic aplicado a la configuración: lee variables de entorno y `.env`, y las valida con tipos. | `Settings` en `config.py` |
| **SecretStr** | Tipo de Pydantic para secretos: se muestra como `**********` al imprimirlo o loguearlo. Para leerlo hay que llamar `.get_secret_value()`. | `anthropic_api_key` |
| **Literal** | Tipo que solo acepta ciertos valores exactos. Como una unión de strings en TS: `'dev' \| 'test' \| 'prod'`. | `environment: Literal["dev", "test", "prod"]` |
| **Inyección de dependencias (`Depends`)** | FastAPI crea y pasa las dependencias a cada endpoint; así se pueden reemplazar en tests. | `SettingsDep` en `/health` |
| **`dependency_overrides`** | Diccionario de FastAPI para sustituir una dependencia por otra (típico en tests). | El fixture `client` usa una config de test. |
| **`lru_cache`** | Decorador que memoriza el resultado de una función. Usado sin argumentos funciona como un singleton perezoso. | `get_settings()` |
| **Health check (liveness)** | Endpoint barato que dice "el proceso está vivo". No debe depender de servicios externos. | `GET /health` |
| **pytest / fixture** | pytest es el framework de tests (como Jest/Vitest). Un fixture prepara y limpia recursos para los tests y se inyecta por nombre de parámetro. | Fixture `client` en `tests/test_health.py` |
| **monkeypatch** | Fixture de pytest para cambiar variables de entorno o atributos solo durante un test. | `monkeypatch.setenv("ENVIRONMENT", "prod")` |
| **TestClient** | Cliente HTTP que llama a la app FastAPI en memoria, sin levantar servidor. Como `supertest` en Node. | `client.get("/health")` |
| **Conventional Commits** | Convención de mensajes de commit con prefijo de tipo (`feat:`, `fix:`, `test:`, `docs:`). | `feat: setup inicial con FastAPI y /health` |
| **Supply chain attack** | Ataque mediante dependencias: un paquete malicioso o con nombre parecido (typosquatting) que instalas sin verificar. | No instalamos `httpx2` a ciegas solo porque lo sugería un warning. |
| **Liveness vs. readiness** | *Liveness* (`/health`): "¿el proceso está vivo?", no toca servicios externos. *Readiness* (`/ready`): "¿puedo atender tráfico?", sí revisa DB/LLM. Si el liveness dependiera de Gemini, una caída de Gemini haría que el orquestador reinicie un servidor sano. | Hoy solo existe `/health`; `/ready` se puede sumar cuando haya DB. |
| **Orquestador** | Sistema que ejecuta y vigila contenedores/procesos y los reinicia si fallan (Docker, Kubernetes, Cloud Run). Usa los health checks para decidir. | Consultaría `/health` cada pocos segundos. |
| **Mock / fake** | Objeto falso que reemplaza a uno real en los tests y devuelve respuestas predefinidas (*canned responses*). | En la etapa 4, un `FakeLLM` reemplaza a Claude vía `dependency_overrides`: tests gratis y rápidos. |
| **Determinista** | Mismo input → siempre el mismo output. Un LLM real no lo es; por eso en tests unitarios se usa un mock. | El `FakeLLM` siempre responde lo mismo. |
| **Dependencias transitivas** | Las dependencias de tus dependencias. | Declaramos 3 en `pyproject.toml`, pero `uv.lock` fija ~31 paquetes. |
| **Version range vs. pinned version** | Rango (`fastapi>=0.165.0`) = "esta o cualquier mayor"; *pinned* = versión exacta. `pyproject.toml` declara rangos, `uv.lock` fija exactas (con hash). | Por eso se commitea `uv.lock`: *reproducible builds*. |
| **Reproducible build** | Instalar/compilar en cualquier máquina y en cualquier momento da exactamente el mismo resultado. | `uv sync` con el `uv.lock` commiteado. |
