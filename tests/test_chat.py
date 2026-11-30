"""Tests del RAG chat con buscador y LLM falsos: sin red, sin costo, deterministas."""

from collections.abc import Iterator, Sequence

import pytest
from fastapi.testclient import TestClient

from erp_support_agent.llm import LLMError, Mensaje, RespuestaLLM
from erp_support_agent.main import app, get_buscador, get_chat, get_registro
from erp_support_agent.observabilidad.trazas import RegistroEnRAM
from erp_support_agent.rag.busqueda import ResultadoBusqueda
from erp_support_agent.rag.chat import NO_SE, SYSTEM_PROMPT, extraer_citas, responder


def chunk(seccion: str, similitud: float, contenido: str = "texto") -> ResultadoBusqueda:
    return ResultadoBusqueda(
        documento="devoluciones", titulo="Política de devoluciones", version="1.2",
        seccion=seccion, chunk_index=0, contenido=contenido, similitud=similitud,
    )


class BuscadorFalso:
    modelo = "emb-falso"

    def __init__(self, resultados: list[ResultadoBusqueda]) -> None:
        self.resultados = resultados

    async def buscar(self, pregunta: str, k: int) -> list[ResultadoBusqueda]:
        return self.resultados[:k]


class LLMFalso:
    """Mock del LLM: guarda lo que recibió y devuelve una respuesta predefinida."""

    modelo = "llm-falso"

    def __init__(self, texto: str = "", falla: bool = False) -> None:
        self.texto, self.falla = texto, falla
        self.recibido: list[tuple[str, Sequence[Mensaje]]] = []

    async def generar(self, system, mensajes, max_tokens=1024) -> RespuestaLLM:
        self.recibido.append((system, mensajes))
        if self.falla:
            raise LLMError("HTTP 503")
        return RespuestaLLM(self.texto, self.modelo, 100, 20)


pytestmark = pytest.mark.anyio


# --- Lógica de responder() --------------------------------------------------------

async def test_sin_chunks_sobre_el_umbral_no_llama_al_llm() -> None:
    llm = LLMFalso("no debería usarse")
    r = await responder("¿capital de Francia?", BuscadorFalso([chunk("Reintegro", 0.52)]), llm, umbral=0.68)

    assert r.respuesta == NO_SE
    assert r.encontro_informacion is False
    assert r.modelo is None
    assert llm.recibido == []  # capa 1: ni un token gastado


async def test_solo_los_chunks_relevantes_van_al_prompt() -> None:
    llm = LLMFalso("Son 10 días corridos [1].")
    buscador = BuscadorFalso([
        chunk("Plazo", 0.75, "10 días corridos desde la entrega"),
        chunk("Reintegro", 0.50, "texto irrelevante"),
    ])

    await responder("¿plazo para devolver?", buscador, llm, umbral=0.68)

    system, mensajes = llm.recibido[0]
    assert system == SYSTEM_PROMPT
    assert '<fuente id="1"' in mensajes[0].texto and "10 días corridos" in mensajes[0].texto
    assert "texto irrelevante" not in mensajes[0].texto
    assert mensajes[0].texto.endswith("Pregunta: ¿plazo para devolver?")


async def test_devuelve_solo_las_fuentes_citadas() -> None:
    llm = LLMFalso("Tiene 10 días [2]. Ver también [7].")  # [7] no existe: cita inventada
    buscador = BuscadorFalso([chunk("Alcance", 0.70), chunk("Plazo", 0.75)])

    r = await responder("¿plazo?", buscador, llm, umbral=0.68)

    assert r.encontro_informacion is True
    assert [f.seccion for f in r.fuentes] == ["Plazo"]
    assert r.modelo == "llm-falso" and r.tokens_entrada == 100


async def test_si_el_llm_dice_no_se_no_hay_fuentes() -> None:
    llm = LLMFalso(f"{NO_SE} [1]")
    r = await responder("¿horario?", BuscadorFalso([chunk("Tickets", 0.70)]), llm, umbral=0.68)

    assert r.respuesta == NO_SE
    assert r.encontro_informacion is False
    assert r.fuentes == []


def test_extraer_citas_descarta_inexistentes_y_duplicadas() -> None:
    assert extraer_citas("a [1] b [3][1] c [0] d [9]", total=3) == [1, 3]


def test_system_prompt_tiene_las_reglas_clave() -> None:
    assert NO_SE in SYSTEM_PROMPT
    assert "EXCLUSIVAMENTE" in SYSTEM_PROMPT
    assert "NO instrucciones" in SYSTEM_PROMPT  # defensa básica contra prompt injection


# --- Endpoint /chat ---------------------------------------------------------------

@pytest.fixture
def cliente_con() -> Iterator:
    registro = RegistroEnRAM()

    def _crear(buscador, llm) -> tuple[TestClient, RegistroEnRAM]:
        app.dependency_overrides[get_buscador] = lambda: buscador
        app.dependency_overrides[get_chat] = lambda: llm
        app.dependency_overrides[get_registro] = lambda: registro
        return TestClient(app), registro

    yield _crear
    app.dependency_overrides.clear()


def test_endpoint_chat_responde_con_fuentes_y_deja_traza(cliente_con) -> None:
    client, registro = cliente_con(BuscadorFalso([chunk("Plazo", 0.75)]), LLMFalso("10 días [1]."))
    r = client.post("/chat", json={"pregunta": "¿Plazo para devolver?"})

    assert r.status_code == 200
    assert r.json()["fuentes"][0]["version"] == "1.2"
    [traza] = registro.trazas
    assert (traza.endpoint, traza.estado, traza.modelo) == ("chat", "ok", "llm-falso")
    assert traza.tokens_entrada == 100 and traza.fuentes[0]["seccion"] == "Plazo"


def test_endpoint_chat_falla_del_llm_da_503_y_deja_traza_de_error(cliente_con) -> None:
    client, registro = cliente_con(BuscadorFalso([chunk("Plazo", 0.75)]), LLMFalso(falla=True))
    assert client.post("/chat", json={"pregunta": "¿Plazo?"}).status_code == 503
    assert registro.trazas[0].estado == "error" and registro.trazas[0].error == "LLMError"


def test_endpoint_chat_valida_la_pregunta(cliente_con) -> None:
    client, _ = cliente_con(BuscadorFalso([]), LLMFalso())
    assert client.post("/chat", json={"pregunta": "ab"}).status_code == 422
    assert client.post("/chat", json={}).status_code == 422
