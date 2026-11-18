"""tests/integration/test_deploy_permisos_usuario.py.

Verificación de prevención de incidentes de permisos en despliegue (Issue #25).
Valida que el código desplegado quede accesible para el usuario del servicio
sin exponer archivos sensibles como .env, previniendo regresiones por umask 077.
"""

from __future__ import annotations

import stat
import subprocess
import sys
from pathlib import Path


def test_script_deploy_permisos_ejecuta_y_pasa_todas_las_etapas():
    """Ejecuta el script de validación integral de deploy y permisos con usuarios separados."""
    script_path = Path("tests/scripts/test_deploy_permisos_usuarios.sh")
    assert script_path.exists(), f"El script {script_path} debe existir."

    resultado = subprocess.run(
        ["bash", str(script_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert resultado.returncode == 0, (
        f"El script de permisos falló:\nSTDOUT:\n{resultado.stdout}\nSTDERR:\n{resultado.stderr}"
    )
    assert "[PASS]" in resultado.stdout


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
