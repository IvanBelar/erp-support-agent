"""Configuración compartida de pytest (se carga sola, como un setupFiles de Jest)."""

import asyncio
import sys

import pytest

from erp_support_agent.config import Settings


@pytest.fixture
def anyio_backend() -> tuple[str, dict]:
    """Los tests marcados con @pytest.mark.anyio corren sobre asyncio.

    En Windows usamos el loop Selector: psycopg async no funciona con el Proactor
    (solo importa en los tests de integración, que hablan con Postgres).
    """
    opciones = {"loop_factory": asyncio.SelectorEventLoop} if sys.platform == "win32" else {}
    return ("asyncio", opciones)


@pytest.fixture(autouse=True)
def sin_env_real(monkeypatch: pytest.MonkeyPatch) -> None:
    """autouse = se aplica a TODOS los tests sin pedirlo.

    El lifespan de la app llama a get_settings() al arrancar; sin esto leería el
    .env real y abriría una conexión a Supabase durante los tests. Así ningún
    test usa credenciales reales ni sale a la red.
    """
    monkeypatch.setattr("erp_support_agent.main.get_settings", lambda: Settings(_env_file=None))
