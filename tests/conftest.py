"""Configuración compartida de pytest (se carga sola, como un setupFiles de Jest)."""

import pytest


@pytest.fixture
def anyio_backend() -> str:
    """Los tests marcados con @pytest.mark.anyio corren sobre asyncio."""
    return "asyncio"
