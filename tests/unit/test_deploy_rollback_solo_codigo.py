"""tests/unit/test_deploy_rollback_solo_codigo.py — Tests DEV-3 (#402): rollback solo de código sin restaurar dump automáticamente."""

import json
import shutil
import subprocess
from pathlib import Path

from scripts.verificar_politica_pr import _entorno_sin_git_de_hook
from tests.fakes.gh import escribir_stub_gh

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "deploy-local.sh"
GIT_REAL = shutil.which("git") or "/usr/bin/git"


def _escribir_stub(ruta: Path, cuerpo: str) -> None:
    ruta.write_text("#!/bin/bash\n" + cuerpo + "\n", encoding="utf-8")
    ruta.chmod(0o755)


def _preparar_entorno_deploy(tmp_path: Path) -> tuple[Path, Path, Path, dict[str, str]]:
    remoto = tmp_path / "app"
    backups = remoto / "backups"
    stubs = tmp_path / "stubs"
    venv = remoto / ".venv" / "bin"
    log = tmp_path / "llamadas.log"
    for d in (stubs, venv, backups):
        d.mkdir(parents=True, exist_ok=True)
    log.touch()

    _escribir_stub(stubs / "sudo", 'echo "sudo $*" >> "$LOG"')
    _escribir_stub(stubs / "systemctl", 'echo "systemctl $*" >> "$LOG"')
    _escribir_stub(stubs / "mysqldump", 'echo "mysqldump $*" >> "$LOG"\necho "-- Dump completed"')
    _escribir_stub(stubs / "mysql", 'echo "mysql $*" >> "$LOG"\ncat > /dev/null')
    escribir_stub_gh(stubs)
    _escribir_stub(venv / "pip", 'echo "pip $*" >> "$LOG"')
    _escribir_stub(venv / "pip-sync", 'echo "pip-sync $*" >> "$LOG"')
    _escribir_stub(venv / "alembic", 'echo "alembic $*" >> "$LOG"')
    _escribir_stub(
        venv / "python",
        """
if [[ "$*" == *import*src.main* ]]; then exit 0; fi
if [[ "$*" == *check_pending_migrations* ]]; then
    echo '{"pending_count": 1, "requires_exclusive_ddl": false}'
    exit 0
fi
if [[ "$*" == *certificar_deploy* ]]; then
    [ -n "${CERT_FALLA:-}" ] && exit 1
    exit 0
fi
exit 0
""",
    )

    env = _entorno_sin_git_de_hook()
    env.update(
        {
            "PATH": f"{stubs}:{env.get('PATH', '')}",
            "LOG": str(log),
            "DEPLOY_REMOTE_DIR": str(remoto),
            "DEPLOY_BACKUP_DIR": str(backups),
            "CERT_FALLA": "1",
        }
    )

    def git(*args: str) -> None:
        subprocess.run([GIT_REAL, *args], cwd=remoto, env=env, check=True, capture_output=True, text=True)

    git("init", "-b", "develop")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@test.local")
    (remoto / "requirements.lock").write_text("pkg==1.0\n", encoding="utf-8")
    (remoto / ".env").write_text("DB_HOST=127.0.0.1\nDB_USER=u\nDB_PASSWORD=p\nDB_NAME=n\n", encoding="utf-8")
    (remoto / "scripts").mkdir(exist_ok=True)
    (remoto / "scripts" / "check_pending_migrations.py").write_text("# stub\n", encoding="utf-8")
    (remoto / "scripts" / "certificar_deploy.py").write_text("# stub\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "v1")
    git("tag", "v2026.11.28")

    (remoto / "version.txt").write_text("v2\n", encoding="utf-8")
    git("add", "version.txt")
    git("commit", "-m", "v2")
    git("tag", "v2026.12.01")

    return remoto, backups, log, env


def test_rollback_sin_restaurar_dump_emite_informe_tipo_codigo(tmp_path):
    """Si falla la certificación tras migrar, revierte solo código, no ejecuta mysql < dump y reporta tipo_rollback='codigo'."""
    remoto, _backups, log, env = _preparar_entorno_deploy(tmp_path)
    reporte = tmp_path / "informe_rb.json"

    res = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "v2026.12.01",
            "--confirmado-por",
            "dueño",
            "--entorno",
            "staging",
            "--salida",
            str(reporte),
        ],
        cwd=remoto,
        env=env,
        capture_output=True,
        text=True,
    )

    assert res.returncode != 0
    assert reporte.is_file(), f"No se generó informe de rollback. stderr={res.stderr}"
    data = json.loads(reporte.read_text(encoding="utf-8"))
    assert data["resultado"] == "rollback"
    assert data["tipo_rollback"] == "codigo"
    assert data["ventana_datos_perdidos_minutos"] == 0
    log_txt = log.read_text(encoding="utf-8")
    assert "mysql " not in log_txt


def test_deploy_local_exige_flag_explicito_para_restaurar_dump():
    """DEV-3 (#402): deploy-local.sh solo restaura dump si se pasa --restaurar-dump."""
    contenido = SCRIPT.read_text(encoding="utf-8")
    assert '"$RESTAURAR_DUMP" = true' in contenido
    assert 'informe["tipo_rollback"]' in contenido
    assert 'informe["ventana_datos_perdidos_minutos"]' in contenido
