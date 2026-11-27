"""tests/unit/test_configuracion_almacenamiento_facturas.py — configuración de almacenamiento de PDFs (#331)."""

import os

from src.infrastructure.settings.config import Settings


def _settings(monkeypatch, **overrides) -> Settings:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DEFAULT_USER_PASSWORD", "clave-de-prueba-0123456789")
    return Settings(_env_file=None, **overrides)


def test_dir_almacenamiento_facturas_por_defecto(monkeypatch):
    settings = _settings(monkeypatch)
    assert settings.DIR_ALMACENAMIENTO_FACTURAS == "/var/data/facturas"
    assert settings.ruta_almacenamiento_facturas == "/var/data/facturas"


def test_dir_almacenamiento_facturas_relativo_resuelve_raiz(monkeypatch):
    settings = _settings(monkeypatch, DIR_ALMACENAMIENTO_FACTURAS="storage/facturas")
    assert settings.DIR_ALMACENAMIENTO_FACTURAS == "storage/facturas"
    assert os.path.isabs(settings.ruta_almacenamiento_facturas)
    assert settings.ruta_almacenamiento_facturas.endswith("storage/facturas")
