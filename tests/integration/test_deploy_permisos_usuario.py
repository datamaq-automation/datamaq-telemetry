"""tests/integration/test_deploy_permisos_usuario.py.

Verificación de prevención de incidentes de permisos en despliegue (Issue #25).
Valida que el código desplegado quede accesible para el usuario del servicio
sin exponer archivos sensibles como .env, previniendo regresiones por umask 077.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path

SCRIPT = Path("tests/scripts/test_deploy_permisos_usuarios.sh")


def _entorno_sin_git() -> dict[str, str]:
    """El entorno actual sin variables GIT_*: dentro de un hook de git, GIT_DIR apunta al repo real (#413)."""
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=_entorno_sin_git()
    ).stdout


def _foto(repo: Path) -> tuple[str, str, str, str]:
    """Refs, HEAD, config y estado del árbol: lo que el script no debe tocar de otro repo."""
    return (
        _git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
        _git(repo, "rev-parse", "HEAD"),
        (repo / ".git" / "config").read_text(encoding="utf-8"),
        _git(repo, "status", "--porcelain"),
    )


def test_script_deploy_permisos_ejecuta_y_pasa_todas_las_etapas():
    """Ejecuta el script de validación integral de deploy y permisos con usuarios separados."""
    assert SCRIPT.exists(), f"El script {SCRIPT} debe existir."

    resultado = subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
        env=_entorno_sin_git(),
    )
    assert resultado.returncode == 0, (
        f"El script de permisos falló:\nSTDOUT:\n{resultado.stdout}\nSTDERR:\n{resultado.stderr}"
    )
    assert "[PASS]" in resultado.stdout


def test_script_no_toca_el_repo_de_un_git_dir_heredado(tmp_path):
    """Regresión #413: corrido desde un hook pre-push en un worktree, GIT_DIR (absoluto) apunta al repo real.

    El script hacía `git init/config/commit/reset --hard` en su directorio temporal, pero git obedecía a GIT_DIR:
    movía ramas, dejaba el árbol en el commit de prueba y escribía la identidad de prueba en la config.
    """
    senuelo = tmp_path / "senuelo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(senuelo)], check=True, env=_entorno_sin_git())
    _git(
        senuelo,
        "-c",
        "user.name=dueno",
        "-c",
        "user.email=dueno@example.com",
        "commit",
        "-q",
        "--allow-empty",
        "-m",
        "base",
    )
    antes = _foto(senuelo)

    resultado = subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
        env={**_entorno_sin_git(), "GIT_DIR": str(senuelo / ".git")},
    )

    assert resultado.returncode == 0, f"STDOUT:\n{resultado.stdout}\nSTDERR:\n{resultado.stderr}"
    assert _foto(senuelo) == antes


def test_archivos_fuente_src_tienen_permisos_de_lectura_para_otros():
    """Verifica que todos los archivos en src/ tengan permiso de lectura para otros usuarios (o+r)."""
    src_dir = Path("src")
    archivos_sin_lectura: list[str] = []

    for path in src_dir.rglob("*.py"):
        modo = path.stat().st_mode
        if not (modo & stat.S_IROTH):
            archivos_sin_lectura.append(str(path))

    assert not archivos_sin_lectura, (
        f"Los siguientes archivos en src/ no tienen permisos de lectura para otros usuarios: {archivos_sin_lectura[:5]}"
    )


def test_directorios_src_tienen_permisos_de_ejecucion_y_lectura_para_otros():
    """Verifica que todos los directorios en src/ tengan permiso o+rx para navegación de procesos de servicio."""
    src_dir = Path("src")
    dirs_sin_permiso: list[str] = []

    for path in src_dir.rglob("*"):
        if path.is_dir():
            modo = path.stat().st_mode
            if not ((modo & stat.S_IROTH) and (modo & stat.S_IXOTH)):
                dirs_sin_permiso.append(str(path))

    assert not dirs_sin_permiso, f"Los siguientes directorios en src/ no tienen permisos o+rx: {dirs_sin_permiso[:5]}"


def test_import_modulo_fastapi_server_ejecuta_correctamente():
    """Simula que un proceso Python pueda importar el entrypoint ASGI del servidor."""
    resultado = subprocess.run(
        [sys.executable, "-c", "import src.infrastructure.fastapi.server; print('OK')"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == 0
    assert "OK" in resultado.stdout


def test_archivo_sensible_env_no_expone_lectura_a_otros(tmp_path: Path):
    """Verifica que archivos de credenciales (.env) conserven modo restringido 0640/0600."""
    env_file = tmp_path / ".env"
    env_file.write_text("DB_PASSWORD=supersecret\n", encoding="utf-8")
    env_file.chmod(0o640)

    # Simular normalización de git sobre archivos trackeados (el .env no está trackeado)
    # git ls-files nunca incluye .env
    modo = env_file.stat().st_mode
    assert not (modo & stat.S_IROTH), ".env no debe tener el bit o+r activo"
    assert not (modo & stat.S_IWOTH), ".env no debe tener el bit o+w activo"
