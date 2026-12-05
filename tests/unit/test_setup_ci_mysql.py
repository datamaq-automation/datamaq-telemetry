"""tests/unit/test_setup_ci_mysql.py — Pruebas unitarias para aprovisionamiento CI MySQL (#399)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine

from tests.helpers import mysql as ayuda_mysql
from tests.helpers.mysql import solo_conectar_a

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


def _correr_con_mysql_falso(tmp_path: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], str]:
    log = tmp_path / "mysql.log"
    stub = tmp_path / "mysql"
    stub.write_text(
        f'#!/bin/bash\necho "argv: $*" >> "{log}"\n'
        f'if [[ "$*" == *"SHOW GRANTS"* ]]; then echo "GRANT ALL PRIVILEGES ON \\`datamaq_ci\\`.* TO x"; exit 0; fi\n'
        f'sed "s/^/stdin: /" >> "{log}"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    res = subprocess.run(
        [str(SCRIPT_PATH), "--dest-file", str(tmp_path / "creds.env"), "--force-password", "clave_de_prueba", *args],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "HOME": str(tmp_path)},
    )
    return res, log.read_text(encoding="utf-8") if log.exists() else ""


def test_la_clave_va_por_stdin_y_el_archivo_queda_en_600(tmp_path: Path):
    res, log = _correr_con_mysql_falso(tmp_path)

    assert res.returncode == 0, res.stderr
    assert all("clave_de_prueba" not in linea for linea in log.splitlines() if linea.startswith("argv:"))
    assert "IDENTIFIED BY 'clave_de_prueba'" in log
    assert "clave_de_prueba" not in res.stdout + res.stderr
    assert (tmp_path / "creds.env").stat().st_mode & 0o777 == 0o600


def test_el_dry_run_no_muestra_la_clave(tmp_path: Path):
    res, log = _correr_con_mysql_falso(tmp_path, "--dry-run")

    assert res.returncode == 0
    assert log == ""
    assert "clave_de_prueba" not in res.stdout


@pytest.mark.parametrize("base", ["datamaq_telemetry", "datamaq_ci`.* , `otra"])
def test_solo_aprovisiona_la_base_de_test(tmp_path: Path, base: str):
    res, log = _correr_con_mysql_falso(tmp_path, "--db-name", base)

    assert res.returncode == 2
    assert log == ""


_URL = "mysql+pymysql://ci_test:secreta@127.0.0.1:3306/{}"


def test_guardia_rechaza_una_base_distinta_de_datamaq_ci():
    with pytest.raises(AssertionError, match="Seguridad: base debe ser 'datamaq_ci'"):
        ayuda_mysql.exigir_datamaq_ci(_URL.format("datamaq_telemetry"))
    ayuda_mysql.exigir_datamaq_ci(_URL.format("datamaq_ci"))


@pytest.mark.parametrize(
    ("entorno", "esperado"),
    [
        # La base todavía no existe en el runner: CI no puede fallar por eso.
        ({"CI": "true", "GITHUB_ACTIONS": "true"}, pytest.skip.Exception),
        ({"MYSQL_TEST_OBLIGATORIO": "1"}, pytest.fail.Exception),
    ],
)
def test_sin_mysql_se_saltea_salvo_que_sea_obligatorio(monkeypatch: pytest.MonkeyPatch, entorno, esperado):
    monkeypatch.delenv("MYSQL_TEST_OBLIGATORIO", raising=False)
    for clave, valor in entorno.items():
        monkeypatch.setenv(clave, valor)

    with pytest.raises(esperado, match="sin conexión"):
        ayuda_mysql.sin_mysql("sin conexión")


def test_la_url_sale_solo_del_entorno(monkeypatch: pytest.MonkeyPatch):
    for clave in ("MYSQL_TEST_URL", "TEST_MYSQL_URL", "DATABASE_URL_TEST"):
        monkeypatch.delenv(clave, raising=False)
    assert ayuda_mysql.url_mysql_test() is None

    monkeypatch.setenv("TEST_MYSQL_URL", _URL.format("datamaq_ci"))
    assert ayuda_mysql.url_mysql_test() == _URL.format("datamaq_ci")


def test_el_gauntlet_tolera_un_env_test_sin_la_variable(tmp_path: Path):
    gauntlet = (RAIZ / "scripts" / "gauntlet.sh").read_text(encoding="utf-8")
    bloque = gauntlet[gauntlet.index("# Cargar credenciales de test CI") : gauntlet.index("_time_now()")]
    (tmp_path / ".env.test").write_text("OTRA=1\n", encoding="utf-8")

    res = subprocess.run(
        ["bash", "-c", f'set -Eeuo pipefail\n{bloque}\necho "url=[${{MYSQL_TEST_URL:-}}]"'],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)},
    )

    assert res.returncode == 0, res.stderr


def test_el_workflow_no_vuelca_las_credenciales_al_entorno_de_actions():
    # GITHUB_ENV se imprime en el log de cada paso: la URL con la clave quedaría a la vista.
    assert ".env.test" not in (RAIZ / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "otra",
    [
        "mysql+pymysql://root@127.0.0.1:3306/datamaq_telemetry",
        "mysql+pymysql://ci_test@127.0.0.1:3306/otra",
        "mysql+pymysql://ci_test@10.0.0.9:3306/datamaq_ci",
    ],
)
def test_no_deja_conectar_si_la_url_efectiva_no_es_la_de_test(otra: str):
    with solo_conectar_a("mysql+pymysql://ci_test@127.0.0.1:3306/datamaq_ci"):
        with pytest.raises(AssertionError, match="URL efectiva"):
            create_engine(otra).connect()


@pytest.mark.parametrize("workflow", ["ci.yml", "ci-nightly.yml"])
def test_el_workflow_exige_mysql_solo_si_la_variable_del_repo_lo_pide(workflow: str):
    jobs = yaml.safe_load((RAIZ / ".github" / "workflows" / workflow).read_text(encoding="utf-8"))["jobs"]
    entorno = [j["env"] for j in jobs.values() if "MYSQL_TEST_OBLIGATORIO" in j.get("env", {})]

    assert [e["MYSQL_TEST_OBLIGATORIO"] for e in entorno] == ["${{ vars.MYSQL_TEST_OBLIGATORIO || '0' }}"]
