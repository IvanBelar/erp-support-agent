"""Punto de entrada HTTP de la aplicación (FastAPI)."""

from typing import Annotated, Literal

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from erp_support_agent import __version__
from erp_support_agent.config import Settings, get_settings

app = FastAPI(title="erp-support-agent", version=__version__)


class HealthResponse(BaseModel):
    """Contrato de respuesta de /health (FastAPI lo valida y lo publica en /docs)."""

    status: Literal["ok"]
    app: str
    environment: str
    version: str


# `Annotated[Settings, Depends(get_settings)]` = "inyéctame la config".
# FastAPI llama a get_settings() por nosotros; en tests podemos sustituirla.
SettingsDep = Annotated[Settings, Depends(get_settings)]


@app.get("/health", response_model=HealthResponse)
async def health(settings: SettingsDep) -> HealthResponse:
    """Liveness check: responde si el proceso está vivo. No toca DB ni LLM."""
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        environment=settings.environment,
        version=__version__,
    )


def run() -> None:
    """Arranca el servidor de desarrollo: `uv run erp-support-agent`."""
    import uvicorn

    uvicorn.run("erp_support_agent.main:app", host="127.0.0.1", port=8000, reload=True)
