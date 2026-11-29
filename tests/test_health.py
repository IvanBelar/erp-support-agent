"""Tests de la etapa 1: /health y configuración."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from erp_support_agent.config import Settings, get_settings
from erp_support_agent.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Cliente HTTP en memoria con una config de test (sin leer el .env real)."""
    test_settings = Settings(_env_file=None, app_name="erp-test", environment="test")
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()  # limpiar para no contaminar otros tests


def test_health_returns_ok(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["app"] == "erp-test"
    assert body["environment"] == "test"
    assert "version" in body


def test_settings_read_from_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    # monkeypatch modifica variables de entorno solo durante este test.
    monkeypatch.setenv("ENVIRONMENT", "prod")
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")

    settings = Settings(_env_file=None)

    assert settings.environment == "prod"
    assert settings.log_level == "DEBUG"


def test_invalid_environment_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "staging")  # no está en el Literal

    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_api_key_is_never_printed() -> None:
    fake_key = "sk-ant-fake-123"
    settings = Settings(_env_file=None, anthropic_api_key=SecretStr(fake_key))

    assert fake_key not in repr(settings)
    assert fake_key not in str(settings.anthropic_api_key)
    assert settings.anthropic_api_key is not None
    assert settings.anthropic_api_key.get_secret_value() == fake_key
