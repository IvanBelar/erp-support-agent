"""Configuración de la app, leída de variables de entorno y del archivo `.env`.

Equivalente en Node: `dotenv` + un schema de `zod` que valida `process.env`.
Aquí pydantic-settings hace ambas cosas: carga y valida con tipos.
"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",            # se lee si existe; si no, se usan env vars / defaults
        env_file_encoding="utf-8",
        extra="ignore",             # variables desconocidas en .env no rompen la app
    )

    app_name: str = "erp-support-agent"
    environment: Literal["dev", "test", "prod"] = "dev"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    # Claves: SecretStr evita que se impriman por accidente.
    # print(settings.anthropic_api_key) -> SecretStr('**********')
    # Para usarla de verdad hay que pedirlo explícitamente: .get_secret_value()
    # Son opcionales: cada parte del sistema valida la que necesita al usarla.
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None

    # Conexión directa a Postgres (Supabase). Es SecretStr porque la URL
    # incluye la contraseña: postgresql://usuario:CONTRASEÑA@host:puerto/db
    database_url: SecretStr | None = None

    # Proveedor de embeddings: se cambia aquí (o en .env) sin tocar código.
    # ⚠️ Si se cambia, hay que re-ingestar: vectores de modelos distintos no se comparan.
    embedding_provider: Literal["gemini", "openai"] = "gemini"
    embedding_model: str | None = None  # None = el default del proveedor
    embedding_dimensions: int = 768     # debe coincidir con vector(768) en db/03_rag.sql

    # Chat (LLM). Tier gratuito de Gemini; el fallback se usa si el principal falla.
    # Los modelos se cambian aquí o en .env, sin tocar código.
    llm_model: str = "gemini-3.5-flash"
    llm_fallback_model: str | None = "gemini-3.5-flash-lite"
    llm_timeout_s: float = 30
    # Cuánto "piensa" el modelo antes de responder. Con el default, gemini-3.5-flash
    # tardaba >45 s; con "low" ~2 s. None = no enviar el parámetro.
    llm_thinking_level: Literal["minimal", "low", "medium", "high"] | None = "low"

    # RAG: cuántos chunks recuperar y similitud mínima para considerarlos relevantes.
    # 0.68 sale de scripts/calibrar_umbral.py (dentro ≥ 0.711; casi ≤ 0.653).
    rag_k: int = 4
    rag_umbral: float = 0.68

    # Memoria: cuánto historial reciente entra completo al prompt (el resto se resume)
    memoria_presupuesto_tokens: int = 1500
    memoria_max_mensajes: int = 10

    # Servidor MCP: solo lectura por defecto. Con true se expone también crear_ticket
    # (y la aprobación humana queda en manos del cliente MCP, p. ej. Claude Desktop).
    mcp_permitir_escritura: bool = False


@lru_cache
def get_settings() -> Settings:
    """Devuelve una única instancia de Settings (se lee el .env una sola vez).

    `lru_cache` funciona como un singleton perezoso: la primera llamada crea el
    objeto y las siguientes devuelven el mismo. En tests se reemplaza con
    `app.dependency_overrides` para no depender del .env real.
    """
    return Settings()
