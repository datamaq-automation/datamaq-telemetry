"""tests/integration/test_migraciones_mysql.py — Pruebas de migraciones sobre MySQL (#394)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text

from alembic import command
from scripts.vigilar_migraciones import obtener_migraciones_nuevas
from tests.helpers.mysql import exigir_datamaq_ci, sin_mysql, url_mysql_test

RAIZ = Path(__file__).resolve().parents[2]


def test_guardia_seguridad_base_mysql_debe_ser_datamaq_ci():
    """Test de guardia (Decisión 2026-11-27, D2 y #399): base obligatoria datamaq_ci."""
    db_url = url_mysql_test()
    if not db_url:
        sin_mysql("MYSQL_TEST_URL no configurada; omitiendo test contra MySQL (#394).")
    exigir_datamaq_ci(db_url)
    try:
        with create_engine(db_url).connect() as conn:
            actual = conn.execute(text("SELECT DATABASE()")).scalar()
    except Exception as e:
        sin_mysql(f"No fue posible conectar a MySQL datamaq_ci (#399): {type(e).__name__}")
    assert actual == "datamaq_ci", f"Seguridad: SELECT DATABASE() devolvió '{actual}'"


@pytest.mark.mysql
def test_ciclo_upgrade_downgrade_upgrade_migraciones_en_mysql():
    """Prueba ciclo upgrade → downgrade -1 → upgrade en MySQL (#394)."""
    db_url = url_mysql_test()
    if not db_url:
        sin_mysql("MYSQL_TEST_URL no configurada; omitiendo verificación en vivo contra MySQL (#394).")
    exigir_datamaq_ci(db_url)
    try:
        with create_engine(db_url).connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        sin_mysql(f"No fue posible conectar a MySQL datamaq_ci (#394): {type(e).__name__}")

    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1, f"Múltiples cabezas: {heads}"

    nuevas = obtener_migraciones_nuevas(RAIZ)
    revs = [
        script.get_revision(p.stem.split("_")[0]).revision for p in nuevas if script.get_revision(p.stem.split("_")[0])
    ] or [heads[0]]

    for rev in revs:
        command.upgrade(cfg, rev)
        command.downgrade(cfg, "-1")
        command.upgrade(cfg, rev)
