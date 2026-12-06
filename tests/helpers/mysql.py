"""tests/helpers/mysql.py — Conexión de test a MySQL datamaq_ci (#399).

La URL sale solo del entorno: la carga scripts/gauntlet.sh, ningún test lee archivos .env.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, NoReturn

import pytest
from sqlalchemy import Engine, event, text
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


def vaciar_datamaq_ci(engine: Engine) -> None:
    """Borra todas las tablas, solo si la conexión está efectivamente en `datamaq_ci`."""
    with engine.begin() as conn:
        actual = conn.execute(text("SELECT DATABASE()")).scalar()
        assert actual == "datamaq_ci", f"Seguridad: SELECT DATABASE() devolvió '{actual}'"
        tablas = conn.execute(text("SHOW TABLES")).scalars().all()
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for tabla in tablas:
            conn.execute(text(f"DROP TABLE `{tabla}`"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))


@contextmanager
def solo_conectar_a(url: str) -> Iterator[None]:
    """Falla, antes de abrir la conexión, si algún engine apunta a otro servidor u otra base que `url` (#387)."""
    esperado = make_url(url)
    destino = (esperado.host, esperado.port or 3306, esperado.database)

    def _verificar(dialect: Any, conn_rec: Any, cargs: Any, cparams: dict[str, Any]) -> None:
        real = (cparams.get("host"), cparams.get("port") or 3306, cparams.get("database") or cparams.get("db"))
        assert real == destino, f"Seguridad: la URL efectiva {real} no es la de test {destino}"

    event.listen(Engine, "do_connect", _verificar)
    try:
        yield
    finally:
        event.remove(Engine, "do_connect", _verificar)
