"""Tests unitarios de las herramientas: lógica pura y contratos, sin base de datos."""

import pytest
from pydantic import ValidationError

from erp_support_agent.agente.herramientas import (
    HERRAMIENTAS,
    CrearTicketArgs,
    EstadoPedidoArgs,
    clasificar_disponibilidad,
    palabras_para_like,
)


@pytest.mark.parametrize(
    ("activo", "cantidad", "sobre_pedido", "esperado"),
    [
        (True, 25, False, "inmediata"),
        (True, 0, True, "sobre_pedido"),     # TAL-FER-850: fallback
        (True, None, True, "sobre_pedido"),  # SIE-KRO-185: sin fila de stock
        (True, 0, False, "agotado"),         # HID-AND-1600: sin alternativa
        (False, 2, False, "discontinuado"),  # TAL-VOL-500: aunque tenga stock
    ],
)
def test_clasificar_disponibilidad(activo, cantidad, sobre_pedido, esperado) -> None:
    assert clasificar_disponibilidad(activo, cantidad, sobre_pedido) == esperado


def test_palabras_para_like_escapa_comodines() -> None:
    assert palabras_para_like("Amoladora 230") == ["%amoladora%", "%230%"]
    assert palabras_para_like("100%") == ["%100%"]          # el % no es una palabra
    assert palabras_para_like("a_b") == ["%a\\_b%"]         # _ escapado: literal


def test_hay_cinco_herramientas_y_solo_crear_ticket_es_sensible() -> None:
    assert set(HERRAMIENTAS) == {
        "consultar_stock", "buscar_cliente", "estado_pedido", "buscar_en_manuales", "crear_ticket"
    }
    assert [n for n, h in HERRAMIENTAS.items() if h.sensible] == ["crear_ticket"]


def test_schema_para_el_llm_no_tiene_titulos_y_tiene_descripciones() -> None:
    schema = HERRAMIENTAS["crear_ticket"].schema()

    assert "title" not in str(schema)
    assert schema["properties"]["categoria"]["enum"] == [
        "devolucion", "garantia", "envio", "facturacion", "consulta"
    ]
    assert set(schema["required"]) == {"codigo_cliente", "categoria", "asunto", "descripcion"}
    assert "PED-AAAA-NNNN" in HERRAMIENTAS["estado_pedido"].schema()["properties"]["numero"]["description"]


def test_args_rechazan_lo_que_el_llm_podria_inventar() -> None:
    with pytest.raises(ValidationError):
        EstadoPedidoArgs(numero="pedido 3")  # formato inválido
    with pytest.raises(ValidationError):
        CrearTicketArgs(codigo_cliente="CLI-0001", categoria="queja",  # categoría inexistente
                        asunto="Algo pasó", descripcion="Descripción larga")
    assert EstadoPedidoArgs(numero="ped-2026-0003").numero == "ped-2026-0003"  # minúsculas OK
