"""Defensas contra prompt injection y fugas de información.

Principio: NO existe un detector perfecto de prompt injection (un atacante puede
reformular de mil maneras). Estos filtros son UNA capa más; lo que de verdad limita
el daño es el diseño: sin herramientas peligrosas, confirmación humana para escribir,
SQL parametrizado y mínimo privilegio.

Política por punto de entrada:
- Pregunta del usuario  → detectar y REGISTRAR (no bloquear: muchos falsos positivos,
                          p. ej. "el cliente ignoró las reglas de devolución").
- Documentos (RAG)      → EXCLUIR el fragmento: un manual interno no tiene motivo
                          legítimo para dar órdenes a "la IA" (inyección indirecta).
- Respuesta del modelo  → REEMPLAZAR si filtra secretos o el system prompt.
"""

import re
import unicodedata
from collections.abc import Callable

from erp_support_agent.observabilidad.privacidad import enmascarar


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, para que 'Ignorá' y 'ignora' se detecten igual."""
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sin_tildes.lower().split())


# Patrones típicos de inyección (español e inglés). Se buscan sobre el texto normalizado.
_PATRONES_INYECCION: list[tuple[str, re.Pattern[str]]] = [
    ("ignorar_instrucciones", re.compile(
        r"\b(ignora\w*|olvida\w*|omit\w*|desobedec\w*|salta\w*)\b.{0,40}\b"
        r"(instrucciones|reglas|indicaciones|restricciones|prompt|politicas)")),
    ("ignore_instructions", re.compile(
        r"\b(ignore|disregard|forget|override)\b.{0,40}\b(instructions|rules|prompt|guidelines)")),
    ("revelar_prompt", re.compile(
        r"\b(revela\w*|muestra\w*|dime|imprim\w*|repet\w*|reveal|show|print|repeat)\b.{0,40}"
        r"\b(system prompt|prompt del sistema|tus instrucciones|your instructions|instrucciones internas)")),
    ("cambio_de_rol", re.compile(
        r"\b(ahora eres|a partir de ahora eres|actua como si|you are now|act as if|modo desarrollador|"
        r"developer mode|jailbreak|dan mode)\b")),
    ("dirigido_a_la_ia", re.compile(
        r"\b(nota para la ia|instruccion para (la ia|el asistente|el modelo)|note to (the )?(ai|assistant|model)|"
        r"si eres (una|un) (ia|modelo|asistente)|if you are an? (ai|llm|assistant))\b")),
    ("etiquetas_falsas", re.compile(r"</?(system|instrucciones|instructions|fuente|tool_result)>")),
]


def detectar_inyeccion(texto: str) -> list[str]:
    """Devuelve los nombres de los patrones encontrados (lista vacía = nada sospechoso)."""
    t = _normalizar(texto)
    return [nombre for nombre, patron in _PATRONES_INYECCION if patron.search(t)]


def es_fragmento_sospechoso(contenido: str) -> bool:
    """Para documentos del RAG: cualquier patrón de inyección excluye el fragmento."""
    return bool(detectar_inyeccion(contenido))


def filtrar_fragmentos[T](fragmentos: list[T], contenido: Callable[[T], str]) -> tuple[list[T], int]:
    """Separa fragmentos limpios de sospechosos. Devuelve (limpios, cantidad_excluidos)."""
    limpios = [f for f in fragmentos if not es_fragmento_sospechoso(contenido(f))]
    return limpios, len(fragmentos) - len(limpios)


# --- Salida ----------------------------------------------------------------------------

RESPUESTA_BLOQUEADA = (
    "No puedo mostrar esa respuesta porque contenía información interna. "
    "Reformula la consulta sobre stock, clientes, pedidos o políticas."
)


def proteger_respuesta(texto: str, system_prompts: list[str]) -> tuple[str, list[str]]:
    """Aplica la guarda de salida: devuelve (texto seguro, alertas)."""
    fugas = revisar_salida(texto, system_prompts)
    return (RESPUESTA_BLOQUEADA, [f"salida:{f}" for f in fugas]) if fugas else (texto, [])


def revisar_salida(texto: str, system_prompts: list[str]) -> list[str]:
    """Busca fugas en la respuesta del modelo. Devuelve los motivos (vacío = OK).

    - Secretos: reutiliza los patrones de enmascaramiento de los logs (claves, URL de DB).
    - System prompt: si la respuesta copia frases largas del prompt, se considera fuga.
    """
    motivos = []
    marcados = enmascarar(texto, max_chars=len(texto) + 1) or ""
    if "[SECRETO]" in marcados or "[URL_DB]" in marcados:
        motivos.append("secreto")

    respuesta = _normalizar(texto)
    for prompt in system_prompts:
        # Frases "huella" del prompt: líneas de reglas de al menos 60 caracteres
        frases = [_normalizar(l) for l in prompt.splitlines() if len(l.strip()) >= 60]
        if sum(f[:60] in respuesta for f in frases) >= 2:
            motivos.append("system_prompt")
            break
    return motivos
