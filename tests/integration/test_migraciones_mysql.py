"""tests/integration/test_migraciones_mysql.py — Pruebas de migraciones sobre MySQL (#394)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from sqlalchemy.engine.url import make_url

from alembic import command
from scripts.vigilar_migraciones import obtener_migraciones_nuevas

RAIZ = Path(__file__).resolve().parents[2]


def _obtener_url_mysql_test() -> str | None:
    url = os.getenv("MYSQL_TEST_URL") or os.getenv("TEST_MYSQL_URL") or os.getenv("DATABASE_URL_TEST")
    if url:
        return url
    env_file = Path.home() / ".env.test"
    try:
        if env_file.is_file() and os.access(env_file, os.R_OK):
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("MYSQL_TEST_URL=") or line.startswith("TEST_MYSQL_URL="):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    if val:
                        return val
    except (OSError, PermissionError):
        pass
    return None


@pytest.mark.mysql
def test_guardia_seguridad_base_mysql_debe_ser_datamaq_ci():
    """Test de guardia (Decisión 2026-11-27, D2 y #399): base obligatoria datamaq_ci."""
    db_url = _obtener_url_mysql_test()
    es_ci = os.getenv("CI") == "true" or os.getenv("GITHUB_ACTIONS") == "true"
    if not db_url:
        if es_ci:
            pytest.fail("En CI, MYSQL_TEST_URL es obligatoria para la suite MySQL (#399)")
        pytest.skip("MYSQL_TEST_URL no configurada; omitiendo test contra MySQL (#394).")
    url_obj = make_url(db_url)
    assert url_obj.database == "datamaq_ci", f"Seguridad: base debe ser 'datamaq_ci', no '{url_obj.database}'"
    try:
        with create_engine(db_url).connect() as conn:
            actual_db = conn.execute(text("SELECT DATABASE()")).scalar()
            assert actual_db == "datamaq_ci", (
                f"Seguridad: SELECT DATABASE() devolvió '{actual_db}', debe ser estrictamente 'datamaq_ci'"
            )
    except Exception as e:
        if "Seguridad:" in str(e):
            raise
        if es_ci:
            pytest.fail(f"En CI, no fue posible conectar a MySQL datamaq_ci: {e}")
        pytest.skip("No fue posible conectar a MySQL datamaq_ci en este entorno (#399).")


@pytest.mark.mysql
def test_ciclo_upgrade_downgrade_upgrade_migraciones_en_mysql():
    """Prueba ciclo upgrade → downgrade -1 → upgrade en MySQL (#394)."""
    db_url = _obtener_url_mysql_test()
    es_ci = os.getenv("CI") == "true" or os.getenv("GITHUB_ACTIONS") == "true"
    if not db_url:
        if es_ci:
            pytest.fail("En CI, MYSQL_TEST_URL es obligatoria para verificar migraciones en vivo (#399)")
        pytest.skip("MYSQL_TEST_URL no configurada; omitiendo verificación en vivo contra MySQL (#394).")
    if make_url(db_url).database != "datamaq_ci":
        pytest.fail("Base debe ser 'datamaq_ci'")
    try:
        with create_engine(db_url).connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as e:
        if es_ci:
            pytest.fail(f"En CI, no fue posible conectar a MySQL datamaq_ci: {e}")
        pytest.skip("No fue posible conectar a MySQL datamaq_ci en este entorno (#394).")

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
