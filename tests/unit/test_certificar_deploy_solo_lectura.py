"""tests/unit/test_certificar_deploy_solo_lectura.py — La certificación no escribe ni toca el servicio (#401)."""

import builtins
import io
import json
import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from sqlalchemy import Engine, create_engine, event, text

from scripts import certificar_deploy


class _Respuesta(io.BytesIO):
    status = 200


@pytest.fixture()
def efectos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, list]:
    """Ejecuta la certificación real con HTTP y procesos simulados, registrando todo lo que hace hacia afuera."""
    base = tmp_path / "app.db"
    with create_engine(f"sqlite:///{base}").begin() as conn:
        conn.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32))"))
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{base}")
    registro: dict[str, list] = {"sql": [], "comandos": [], "metodos": [], "escrituras": []}

    def pedir(req, timeout=0):
        registro["metodos"].append(req.get_method())
        cuerpo = {"status": "ready", "commit": "abcdef0", "rama": "develop", "mqtt_habilitado": False}
        return _Respuesta(json.dumps(cuerpo).encode())

    def correr(cmd, *_a, **_k):
        registro["comandos"].append([str(c) for c in cmd])
        return MagicMock(returncode=0, stdout="", stderr="")

    abrir_real = builtins.open

    def abrir(archivo, modo="r", *a, **k):
        if set("wax+") & set(modo):
            registro["escrituras"].append(str(archivo))
        return abrir_real(archivo, modo, *a, **k)

    def anotar_sql(_conn, _cursor, sentencia, *_a):
        registro["sql"].append(sentencia.lstrip().split()[0].upper())

    monkeypatch.setattr(certificar_deploy.urllib.request, "urlopen", pedir)
    monkeypatch.setattr(subprocess, "run", correr)
    monkeypatch.setattr(certificar_deploy.shutil, "which", lambda nombre: f"/usr/bin/{nombre}")
    monkeypatch.setattr(builtins, "open", abrir)
    salida = tmp_path / "informe.json"
    monkeypatch.setattr("sys.argv", ["certificar_deploy.py", "--commit", "abcdef0", "--salida", str(salida)])
    monkeypatch.setenv("DEPLOY_CERT_INTENTOS", "1")

    antes = base.read_bytes()
    event.listen(Engine, "before_cursor_execute", anotar_sql)
    try:
        certificar_deploy.main()
    finally:
        event.remove(Engine, "before_cursor_execute", anotar_sql)
    assert base.read_bytes() == antes
    registro["salida"] = [str(salida)]
    return registro


def test_no_abre_sesion_de_escritura(efectos):
    assert efectos["sql"], "la certificación tiene que haber consultado la base"
    assert set(efectos["sql"]) <= {"SELECT", "PRAGMA", "SHOW"}
    assert set(efectos["metodos"]) == {"GET"}


def test_no_usa_systemctl(efectos):
    assert efectos["comandos"], "la certificación tiene que haber consultado los logs"
    assert {Path(c[0]).name for c in efectos["comandos"]} <= {"journalctl", "alembic"}
    assert not [c for c in efectos["comandos"] if "systemctl" in " ".join(c)]


def test_solo_escribe_su_informe(efectos):
    assert efectos["escrituras"] == efectos["salida"]
