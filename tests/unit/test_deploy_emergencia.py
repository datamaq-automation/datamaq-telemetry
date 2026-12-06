"""tests/unit/test_deploy_emergencia.py — Tests DEV-8 (#406): camino de emergencia --emergencia y runbook."""

import json
import shutil
import subprocess
from pathlib import Path

from scripts.verificar_politica_pr import _entorno_sin_git_de_hook

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "deploy-local.sh"
DOC_DEPLOY = REPO_ROOT / "docs" / "deploy.md"
GIT_REAL = shutil.which("git") or "/usr/bin/git"


def _stub(ruta: Path, cuerpo: str) -> None:
    ruta.write_text("#!/bin/bash\n" + cuerpo + "\n", encoding="utf-8")
    ruta.chmod(0o755)


def test_emergencia_registra_autorizacion_y_motivo_en_informe(tmp_path):
    """DEV-8 (#406): --emergencia registra autorizado_por y motivo_emergencia en el JSON sin tocar el gate restante."""
    remoto = tmp_path / "app"
    backups = remoto / "backups"
    stubs = tmp_path / "stubs"
    venv = remoto / ".venv" / "bin"
    log = tmp_path / "llamadas.log"
    for d in (stubs, venv, backups):
        d.mkdir(parents=True, exist_ok=True)
    log.touch()

    _stub(stubs / "sudo", 'echo "sudo $*" >> "$LOG"')
    _stub(stubs / "systemctl", 'echo "systemctl $*" >> "$LOG"')
    _stub(stubs / "mysqldump", 'echo "mysqldump $*" >> "$LOG"\necho "-- Dump completed"')
    _stub(stubs / "gh", 'echo "failure"')
    _stub(venv / "pip", 'echo "pip $*" >> "$LOG"')
    _stub(venv / "python", "exit 0")

    env = _entorno_sin_git_de_hook()
    env.update(
        {
            "PATH": f"{stubs}:{venv}:{env.get('PATH', '')}",
            "LOG": str(log),
            "DEPLOY_REMOTE_DIR": str(remoto),
            "DEPLOY_BACKUP_DIR": str(backups),
        }
    )

    def git(*args: str) -> None:
        subprocess.run([GIT_REAL, *args], cwd=remoto, env=env, check=True, capture_output=True, text=True)

    git("init", "-b", "main")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@test.local")
    (remoto / "requirements.lock").write_text("pkg==1.0\n", encoding="utf-8")
    (remoto / ".env").write_text("DB_HOST=127.0.0.1\nDB_USER=u\nDB_PASSWORD=p\nDB_NAME=n\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "hotfix")
    git("tag", "v2026.12.03-hotfix1")

    reporte = tmp_path / "informe_emergencia.json"
    res = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "v2026.12.03-hotfix1",
            "--entorno",
            "produccion",
            "--emergencia",
            "--incidente",
            "2026-12-03_mqtt-caido",
            "--autorizado-por",
            "Agustin",
            "--motivo-emergencia",
            "MQTT caido en produccion",
            "--salida",
            str(reporte),
        ],
        cwd=remoto,
        env=env,
        capture_output=True,
        text=True,
    )

    assert res.returncode == 0, res.stderr
    data = json.loads(reporte.read_text(encoding="utf-8"))
    assert data["emergencia"] is True
    assert data["incidente"] == "2026-12-03_mqtt-caido"
    assert data["confirmado_por"] == "Agustin"
    assert data["motivo_emergencia"] == "MQTT caido en produccion"


def test_runbook_deploy_incluye_camino_emergencia_y_plantilla_incidente():
    """DEV-8 (#406): docs/deploy.md documenta --emergencia, venv descartable y plantilla de incidente."""
    contenido = DOC_DEPLOY.read_text(encoding="utf-8")
    assert "--emergencia" in contenido
    assert "venv-emergencia" in contenido
    assert "Plantilla de incidente post-emergencia" in contenido
