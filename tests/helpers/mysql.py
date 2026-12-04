"""tests/helpers/mysql.py — Conexión de test a MySQL datamaq_ci (#399).

La URL sale solo del entorno: la carga scripts/gauntlet.sh, ningún test lee archivos .env.
"""

import os
from typing import NoReturn

import pytest
from sqlalchemy.engine.url import make_url


def url_mysql_test() -> str | None:
    return os.getenv("MYSQL_TEST_URL") or os.getenv("TEST_MYSQL_URL") or os.getenv("DATABASE_URL_TEST")


def exigir_datamaq_ci(url: str) -> None:
    base = make_url(url).database
    assert base == "datamaq_ci", f"Seguridad: base debe ser 'datamaq_ci', no '{base}'"


def sin_mysql(motivo: str) -> NoReturn:
    """Saltea el test. Falla recién cuando MYSQL_TEST_OBLIGATORIO=1, una vez aprovisionada la base en el runner."""
    if os.getenv("MYSQL_TEST_OBLIGATORIO") == "1":
        pytest.fail(motivo)
    pytest.skip(motivo)
