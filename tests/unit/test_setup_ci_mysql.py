"""tests/unit/test_setup_ci_mysql.py — Pruebas unitarias para aprovisionamiento CI MySQL (#399)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy.engine.url import make_url

from tests.integration import test_migraciones_mysql as tmm

RAIZ = Path(__file__).resolve().parents[2]
SCRIPT_PATH = RAIZ / "scripts" / "setup_ci_mysql.sh"


def test_setup_ci_mysql_script_help():
    """Valida que el script responda al flag --help con código 0 y ayuda completa."""
    res = subprocess.run([str(SCRIPT_PATH), "--help"], capture_output=True, text=True, check=False)
    assert res.returncode == 0
    assert "Uso: sudo" in res.stdout
    assert "--db-name" in res.stdout
    assert "--dry-run" in res.stdout


def test_setup_ci_mysql_argumento_invalido():
    """Valida que un argumento no reconocido retorne código 2."""
    res = subprocess.run([str(SCRIPT_PATH), "--argumento-invalido"], capture_output=True, text=True, check=False)
    assert res.returncode == 2
    assert "Error: Argumento no reconocido" in res.stderr


def test_setup_ci_mysql_dry_run():
    """Valida la simulación --dry-run sin efectos secundarios."""
    temp_dest = "/tmp/test_env_dryrun.env"
    res = subprocess.run(
        [
            str(SCRIPT_PATH),
            "--dry-run",
            "--dest-file",
            temp_dest,
            "--force-password",
            "mi_password_seguro_test_123",
            "--db-name",
            "datamaq_ci",
            "--db-user",
            "ci_test",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0
    assert "[DRY-RUN] Sentencias SQL a ejecutar:" in res.stdout
    assert "CREATE DATABASE IF NOT EXISTS `datamaq_ci`" in res.stdout
    assert "GRANT ALL PRIVILEGES ON `datamaq_ci`.* TO 'ci_test'@'localhost';" in res.stdout
    assert "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'ci_test'@'localhost';" in res.stdout
    assert not Path(temp_dest).exists()


def test_guardia_seguridad_aborta_si_apunta_a_base_desarrollo(monkeypatch: pytest.MonkeyPatch):
    """Criterio 3 de #399: la guardia de seguridad aborta si la URL apunta a base distinta de datamaq_ci."""
    url_insegura = "mysql+pymysql://ci_test:secret@127.0.0.1:3306/datamaq_telemetry?charset=utf8mb4"
    monkeypatch.setenv("MYSQL_TEST_URL", url_insegura)
    monkeypatch.delenv("CI", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)

    with pytest.raises(AssertionError, match="Seguridad: base debe ser 'datamaq_ci'"):
        tmm.test_guardia_seguridad_base_mysql_debe_ser_datamaq_ci()


def test_guardia_seguridad_en_ci_falla_si_falta_conexion(monkeypatch: pytest.MonkeyPatch):
    """Criterio 5 de #399: en CI, faltar la conexión o la variable es un error (fail), no skip."""
    monkeypatch.setenv("CI", "true")
    monkeypatch.delenv("MYSQL_TEST_URL", raising=False)
    monkeypatch.delenv("TEST_MYSQL_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_TEST", raising=False)

    with patch("tests.integration.test_migraciones_mysql.Path.is_file", return_value=False):
        with pytest.raises(pytest.fail.Exception, match="En CI, MYSQL_TEST_URL es obligatoria"):
            tmm.test_guardia_seguridad_base_mysql_debe_ser_datamaq_ci()


def test_obtener_url_mysql_test_desde_archivo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Valida lectura de credenciales desde archivo .env.test."""
    monkeypatch.delenv("MYSQL_TEST_URL", raising=False)
    monkeypatch.delenv("TEST_MYSQL_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_TEST", raising=False)

    test_env_file = tmp_path / ".env.test"
    test_env_file.write_text(
        'MYSQL_TEST_URL="mysql+pymysql://ci_test:pass123@127.0.0.1:3306/datamaq_ci?charset=utf8mb4"\n',
        encoding="utf-8",
    )

    with patch("tests.integration.test_migraciones_mysql.Path.home", return_value=tmp_path):
        url = tmm._obtener_url_mysql_test()
        assert url is not None
        url_obj = make_url(url)
        assert url_obj.username == "ci_test"
        assert url_obj.database == "datamaq_ci"
