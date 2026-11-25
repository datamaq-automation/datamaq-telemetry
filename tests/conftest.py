"""tests/conftest.py — Configuración global de entorno para ejecución de suites de pruebas."""

import os
import sys

import pytest

# Asegura que DEFAULT_USER_PASSWORD esté disponible para tests que inicializan Settings sin env específico
os.environ.setdefault("DEFAULT_USER_PASSWORD", "test-default-user-password-seguro")


@pytest.fixture(autouse=True)
def _aislar_active_websockets_global():
    """Garantiza que active_websockets no contamine tests subsiguientes en el mismo worker de xdist (#288).

    Solo actúa si server.py ya fue importado en el worker, evitando la sobrecarga
    de importación en suites que no usan FastAPI.
    """
    yield
    server_mod = sys.modules.get("src.infrastructure.fastapi.server")
    if server_mod is not None:
        active = getattr(server_mod, "active_websockets", None)
        if active:
            active.clear()
