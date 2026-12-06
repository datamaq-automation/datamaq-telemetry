"""tests/unit/test_deploy_pip_sync_y_import.py — Tests DEV-4 (#403): pip-sync en deploy/rollback e import pre-reinicio."""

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


def _preparar_repo_pip_sync(
    tmp_path: Path, pip_sync_cuerpo: str, python_cuerpo: str
) -> tuple[Path, Path, dict[str, str]]:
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
    _escribir_stub(venv / "pip-sync", pip_sync_cuerpo)
    _escribir_stub(venv / "python", python_cuerpo)
    _escribir_stub(venv / "alembic", 'echo "alembic $*" >> "$LOG"')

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

    git("init", "-b", "develop")
    git("config", "user.name", "Test")
    git("config", "user.email", "test@test.local")
    (remoto / "requirements.lock").write_text("pkg==1.0\n", encoding="utf-8")
    (remoto / ".env").write_text("DB_HOST=127.0.0.1\nDB_USER=u\nDB_PASSWORD=p\nDB_NAME=n\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-m", "v1")
    git("tag", "v2026.11.28")

    (remoto / "requirements.lock").write_text("pkg==2.0\n", encoding="utf-8")
    git("add", "requirements.lock")
    git("commit", "-m", "v2")
    git("tag", "v2026.12.01")
    git("checkout", "-q", "v2026.11.28")

    return remoto, log, env


def test_deploy_usa_pip_sync_en_deploy_y_en_rollback_si_falla_import(tmp_path):
    """DEV-4 (#403): usa pip-sync en deploy y, si falla import src.main, revierte y ejecuta pip-sync sin reiniciar."""
    remoto, log, env = _preparar_repo_pip_sync(
        tmp_path,
        pip_sync_cuerpo='echo "pip-sync $* ($(cat requirements.lock | tr -d "\\n"))" >> "$LOG"',
        python_cuerpo='if [[ "$*" == *import*src.main* ]]; then exit 1; fi\nexit 0',
    )

    res = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "v2026.12.01",
            "--confirmado-por",
            "dueño",
            "--entorno",
            "staging",
            "--confirmado-por",
            "dueño",
        ],
        cwd=remoto,
        env=env,
        capture_output=True,
        text=True,
    )

    assert res.returncode != 0
    llamadas = log.read_text(encoding="utf-8").splitlines()
    assert "pip-sync requirements.lock (pkg==2.0)" in llamadas
    assert "pip-sync requirements.lock (pkg==1.0)" in llamadas
    assert not any("systemctl restart" in linea for linea in llamadas)


def test_deploy_exitoso_sincroniza_con_pip_sync_antes_de_import_y_reinicio(tmp_path):
    """DEV-4 (#403): deploy exitoso sincroniza venv con pip-sync antes de validar import y reiniciar."""
    remoto, log, env = _preparar_repo_pip_sync(
        tmp_path,
        pip_sync_cuerpo='echo "pip-sync $*" >> "$LOG"',
        python_cuerpo='echo "python $*" >> "$LOG"\nexit 0',
    )

    res = subprocess.run(
        [
            "bash",
            str(SCRIPT),
            "v2026.12.01",
            "--confirmado-por",
            "dueño",
            "--entorno",
            "staging",
            "--confirmado-por",
            "dueño",
        ],
        cwd=remoto,
        env=env,
        capture_output=True,
        text=True,
    )

    assert res.returncode == 0, res.stderr
    llamadas = log.read_text(encoding="utf-8").splitlines()
    idx_sync = llamadas.index("pip-sync requirements.lock")
    idx_import = next(i for i, linea in enumerate(llamadas) if "import src.main" in linea)
    idx_restart = next(i for i, linea in enumerate(llamadas) if "systemctl restart" in linea)
    assert idx_sync < idx_import < idx_restart
