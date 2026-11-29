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
    # Son opcionales en esta etapa porque todavía no llamamos a ningún LLM.
    anthropic_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None

    # Conexión directa a Postgres (Supabase). Es SecretStr porque la URL
    # incluye la contraseña: postgresql://usuario:CONTRASEÑA@host:puerto/db
    database_url: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    """Devuelve una única instancia de Settings (se lee el .env una sola vez).

    `lru_cache` funciona como un singleton perezoso: la primera llamada crea el
    objeto y las siguientes devuelven el mismo. En tests se reemplaza con
    `app.dependency_overrides` para no depender del .env real.
    """
    return Settings()
