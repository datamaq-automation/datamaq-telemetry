"""tests/infrastructure/test_settings_config.py — Certifica que DEFAULT_USER_PASSWORD es obligatoria."""

import pytest

from src.infrastructure.settings.config import ConfiguracionInvalidaError, Settings


def test_settings_falla_si_default_user_password_ausente(monkeypatch):
    monkeypatch.delenv("DEFAULT_USER_PASSWORD", raising=False)
    with pytest.raises(ConfiguracionInvalidaError):
        Settings(_env_file=None)


def test_settings_falla_si_default_user_password_vacia(monkeypatch):
    with pytest.raises(ConfiguracionInvalidaError):
        Settings(_env_file=None, DEFAULT_USER_PASSWORD="")


def test_settings_falla_si_default_user_password_solo_espacios(monkeypatch):
    with pytest.raises(ConfiguracionInvalidaError):
        Settings(_env_file=None, DEFAULT_USER_PASSWORD="   ")


def test_settings_acepta_default_user_password_valida():
    settings = Settings(_env_file=None, DEBUG=True, DEFAULT_USER_PASSWORD="clave-valida-test-2026")
    assert settings.DEFAULT_USER_PASSWORD == "clave-valida-test-2026"


def test_settings_smtp_tls_seguro_por_defecto():
    settings = Settings(_env_file=None, DEBUG=True, DEFAULT_USER_PASSWORD="clave-valida-test-2026")
    assert settings.SMTP_TLS is True
