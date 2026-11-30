"""Tests del context builder: lógica pura, sin red ni DB."""

from erp_support_agent.memoria.contexto import (
    EstadoConversacion,
    MensajeGuardado,
    construir_contexto,
    estimar_tokens,
)


def conversacion(n: int, tokens: int = 100, resumen: str | None = None, desde: int = 0) -> EstadoConversacion:
    """n mensajes alternando user/assistant, empezando por user, a partir de seq desde+1."""
    mensajes = [
        MensajeGuardado(seq=desde + i, rol="user" if (desde + i) % 2 else "assistant",
                        texto=f"mensaje {desde + i}", tokens=tokens)
        for i in range(1, n + 1)
    ]
    return EstadoConversacion(resumen=resumen, resumen_hasta_seq=desde, mensajes=mensajes)


def test_estimar_tokens() -> None:
    assert estimar_tokens("a" * 400) == 100
    assert estimar_tokens("") == 1  # nunca 0


def test_conversacion_nueva_contexto_vacio() -> None:
    ctx = construir_contexto(EstadoConversacion(None, 0, []))
    assert ctx.historial == [] and ctx.a_resumir == []


def test_conversacion_corta_entra_completa() -> None:
    ctx = construir_contexto(conversacion(4), presupuesto_tokens=1000)
    assert [m.texto for m in ctx.historial] == ["mensaje 1", "mensaje 2", "mensaje 3", "mensaje 4"]
    assert ctx.a_resumir == []


def test_lo_que_no_entra_en_el_presupuesto_se_manda_a_resumir() -> None:
    # 10 mensajes de 100 tokens con presupuesto 450 → entran los últimos 4
    ctx = construir_contexto(conversacion(10), presupuesto_tokens=450)

    assert [m.texto for m in ctx.historial] == ["mensaje 7", "mensaje 8", "mensaje 9", "mensaje 10"]
    assert [m.seq for m in ctx.a_resumir] == [1, 2, 3, 4, 5, 6]
    assert ctx.tokens_estimados == 400


def test_maximo_de_mensajes_aunque_sobre_presupuesto() -> None:
    ctx = construir_contexto(conversacion(10, tokens=1), presupuesto_tokens=10_000, max_mensajes=4)
    assert len(ctx.historial) == 4


def test_la_ventana_siempre_empieza_con_el_usuario() -> None:
    # Presupuesto para 3 mensajes → serían 8,9,10, pero 8 es del asistente → queda 9,10
    ctx = construir_contexto(conversacion(10), presupuesto_tokens=300)
    assert ctx.historial[0].rol == "user"
    assert [m.texto for m in ctx.historial] == ["mensaje 9", "mensaje 10"]
    assert ctx.a_resumir[-1].seq == 8


def test_el_resumen_va_primero_y_marcado_como_dato() -> None:
    ctx = construir_contexto(conversacion(2, desde=6, resumen="El usuario consultó PED-2026-0003."))

    primero = ctx.historial[0]
    assert primero.rol == "user"
    assert "<resumen_conversacion_previa>" in primero.texto and "PED-2026-0003" in primero.texto
    assert [m.texto for m in ctx.historial[1:]] == ["mensaje 7", "mensaje 8"]
