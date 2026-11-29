# erp-support-agent

Asistente de soporte (RAG + agente con tool calling) para el ERP **ficticio** de una distribuidora de herramientas eléctricas. Proyecto de portafolio construido por etapas (setup → RAG → agente → memoria → observabilidad → evals → MCP → seguridad).

> README completo (ES/EN, arquitectura, evals) llega en la etapa 10.

## Correr en local

Requisitos: [uv](https://docs.astral.sh/uv/) (instala Python 3.12 automáticamente).

```bash
cp .env.example .env        # completar valores; .env nunca se sube a git
uv sync                     # crea .venv e instala dependencias
uv run erp-support-agent    # http://127.0.0.1:8000/health  ·  docs: /docs
uv run pytest               # tests
```
