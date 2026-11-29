"""Tests de /search con un buscador falso: sin DB, sin red, sin costo."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from erp_support_agent.main import app, get_buscador
from erp_support_agent.rag.busqueda import ResultadoBusqueda


class BuscadorFalso:
    modelo = "modelo-falso"

    def __init__(self) -> None:
        self.llamadas: list[tuple[str, int]] = []

    async def buscar(self, pregunta: str, k: int) -> list[ResultadoBusqueda]:
        self.llamadas.append((pregunta, k))
        return [
            ResultadoBusqueda(
                documento="devoluciones", titulo="Política de devoluciones", version="1.2",
                seccion="Plazo para devolver un producto", chunk_index=1,
                contenido="El cliente tiene 10 días corridos...", similitud=0.81,
            )
        ][:k]


@pytest.fixture
def buscador() -> BuscadorFalso:
    return BuscadorFalso()


@pytest.fixture
def client(buscador: BuscadorFalso) -> Iterator[TestClient]:
    # conftest.py ya garantiza que el lifespan no abre ningún pool real
    app.dependency_overrides[get_buscador] = lambda: buscador
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def test_search_devuelve_resultados_con_metadatos(client: TestClient, buscador: BuscadorFalso) -> None:
    r = client.get("/search", params={"q": "  me arrepentí de la compra  ", "k": 3})

    assert r.status_code == 200
    body = r.json()
    assert body["modelo_embedding"] == "modelo-falso"
    assert body["resultados"][0]["documento"] == "devoluciones"
    assert body["resultados"][0]["version"] == "1.2"
    assert buscador.llamadas == [("me arrepentí de la compra", 3)]  # se limpian espacios


@pytest.mark.parametrize(
    "params",
    [{"q": "ab"}, {"q": "x" * 501}, {"q": "hola mundo", "k": 0}, {"q": "hola mundo", "k": 11}, {}],
    ids=["q-corta", "q-larga", "k-cero", "k-grande", "sin-q"],
)
def test_search_valida_parametros(client: TestClient, params: dict) -> None:
    assert client.get("/search", params=params).status_code == 422


def test_search_sin_base_configurada_da_503() -> None:
    with TestClient(app) as c:
        r = c.get("/search", params={"q": "hola mundo"})
    assert r.status_code == 503
