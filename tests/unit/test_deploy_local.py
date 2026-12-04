"""tests/unit/test_deploy_local.py — Tests unitarios para scripts/deploy-local.sh (#400, DEV-1)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts.verificar_politica_pr import _entorno_sin_git_de_hook
from tests.fakes.gh import escribir_stub_gh

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy-local.sh"
GIT_REAL = shutil.which("git") or "/usr/bin/git"


def _escribir_stub(ruta: Path, cuerpo: str) -> None:
    ruta.write_text("#!/bin/bash\n" + cuerpo + "\n", encoding="utf-8")
    ruta.chmod(0o755)


class _LocalDeployFixture:
    def __init__(self, base: Path) -> None:
        self.base = base
        self.remoto = base / "app"
        self.backups = self.remoto / "backups"
        self.log = base / "llamadas.log"
        self.stubs = base / "stubs"
        self.venv = self.remoto / ".venv" / "bin"

        for d in (self.stubs, self.venv, self.backups):
            d.mkdir(parents=True, exist_ok=True)

        self.log.touch()

        # Stubs básicos
        _escribir_stub(self.stubs / "sudo", 'echo "sudo $*" >> "$LOG"')
        _escribir_stub(self.stubs / "systemctl", 'echo "systemctl $*" >> "$LOG"')
        _escribir_stub(self.stubs / "mysqldump", 'echo "mysqldump $*" >> "$LOG"')
        _escribir_stub(self.stubs / "mysql", 'echo "mysql $*" >> "$LOG"')
        escribir_stub_gh(self.stubs)

        # Stubs del venv
        _escribir_stub(self.venv / "pip", 'echo "pip $*" >> "$LOG"')
        _escribir_stub(
            self.venv / "python",
            """
if [[ "$*" == *import*src.main* ]]; then
    [ -n "${IMPORT_FALLA:-}" ] && exit 1
    exit 0
fi
if [[ "$*" == *check_pending_migrations* ]]; then
    echo '{"pending_count": 0, "requires_exclusive_ddl": false}'
    exit 0
fi
if [[ "$*" == *certificar_deploy* ]]; then
    [ -n "${CERT_FALLA:-}" ] && exit 1
    exit 0
fi
exit 0
""",
        )
        _escribir_stub(self.venv / "alembic", 'echo "alembic $*" >> "$LOG"')

        # Repo git real en self.remoto. Cada llamada usa cwd=self.remoto y levanta el stderr si falla (#400).
        self._git("init", "-b", "main")
        # Aislamiento: git debe resolver el repo de self.remoto y no uno externo (p. ej. el del proyecto).
        raiz = Path(self._git("rev-parse", "--show-toplevel").strip()).resolve()
        assert raiz == self.remoto.resolve(), f"git resuelve otro repo: {raiz} (esperado {self.remoto})"
        self._git("config", "user.name", "Test")
        self._git("config", "user.email", "test@test.local")

        (self.remoto / "version.txt").write_text("v1", encoding="utf-8")
        (self.remoto / "requirements.lock").write_text("pkg==1.0", encoding="utf-8")
        (self.remoto / ".env").write_text("DB_HOST=127.0.0.1\nDB_USER=u\nDB_PASSWORD=p\nDB_NAME=n\n", encoding="utf-8")

        self._git("add", ".")
        self._git("commit", "-m", "init")
        self._git("tag", "v2026.11.28")

    def _git(self, *args: str) -> str:
        """Ejecuta git en self.remoto. Si falla, el error incluye el stderr de git (antes se perdía)."""
        # Sin GIT_DIR/GIT_INDEX_FILE del hook: git debe operar sobre self.remoto (#400, hallazgo de #213).
        r = subprocess.run(
            [GIT_REAL, *args],
            cwd=self.remoto,
            capture_output=True,
            text=True,
            env=_entorno_sin_git_de_hook(),
        )
        if r.returncode != 0:
            raise RuntimeError(
                f"git {' '.join(args)} falló (código {r.returncode}) en {self.remoto}: {r.stderr.strip()} "
                f"| stdout: {r.stdout.strip()}"
            )
        return r.stdout

    def correr(self, *args: str, umask: int = -1, **env_vars: str) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.stubs}:{self.venv}:/usr/bin:/bin",
            "LOG": str(self.log),
            "DEPLOY_REMOTE_DIR": str(self.remoto),
            "DEPLOY_SERVICE_NAME": "svc-test",
            "DEPLOY_BACKUP_DIR": str(self.backups),
        }
        env.update(env_vars)
        cmd = ["bash", str(SCRIPT), *list(args)]
        return subprocess.run(cmd, cwd=self.remoto, env=env, capture_output=True, text=True, umask=umask)

    @property
    def llamadas(self) -> list[str]:
        if not self.log.exists():
            return []
        return [linea.strip() for linea in self.log.read_text(encoding="utf-8").splitlines() if linea.strip()]


@pytest.fixture
def local_deploy(tmp_path: Path) -> _LocalDeployFixture:
    return _LocalDeployFixture(tmp_path)


def test_rechaza_ejecucion_como_root(local_deploy: _LocalDeployFixture):
    _escribir_stub(local_deploy.stubs / "id", "echo 0")
    r = local_deploy.correr("v2026.11.28")
    assert r.returncode != 0
    assert "no debe ejecutarse como root" in r.stderr


def test_rechaza_tag_inexistente(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("tag_inexistente_123")
    assert r.returncode != 0
    assert "no existe" in r.stderr


@pytest.mark.parametrize(
    ("respuesta", "motivo"),
    [
        ({"conclusion": "failure"}, "no es verde"),
        ({"conclusion": ""}, "no es verde"),
        ({"pr_head": "-"}, "ningún PR"),
        ({"arbol": "0" * 40}, "difiere del árbol"),
        ({"salida": 1}, "falló la consulta"),
    ],
)
def test_gate_de_ci_rechaza_lo_que_no_puede_verificar(local_deploy: _LocalDeployFixture, respuesta, motivo):
    escribir_stub_gh(local_deploy.stubs, **respuesta)
    r = local_deploy.correr("v2026.11.28")
    assert r.returncode == 1
    assert motivo in r.stderr
    assert "systemctl" not in local_deploy.log.read_text(encoding="utf-8")


def test_sin_gh_aborta_el_despliegue(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("v2026.11.28", DEPLOY_GH_BIN="gh-inexistente")
    assert r.returncode == 1
    assert "gh no está disponible" in r.stderr
    assert "systemctl" not in local_deploy.log.read_text(encoding="utf-8")


def test_gate_de_ci_acepta_run_verde_del_head_del_pr(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("v2026.11.28")
    assert "CI verificado" in r.stdout, r.stderr


def test_emergencia_omite_gate_de_ci(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("v2026.11.28", "--emergencia", DEPLOY_GH_BIN="gh-inexistente")
    assert "MODO EMERGENCIA ACTIVO" in r.stdout
    assert "gh no está disponible" not in r.stderr


def test_fallo_de_import_aborta_y_no_reinicia(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("v2026.11.28", "--emergencia", IMPORT_FALLA="1")
    assert r.returncode != 0
    assert "verificación de importación falló" in r.stderr
    assert "sudo systemctl restart svc-test" not in local_deploy.llamadas


def test_deploy_exitoso_genera_informe_json(local_deploy: _LocalDeployFixture, tmp_path: Path):
    archivo_informe = tmp_path / "informe.json"
    r = local_deploy.correr("v2026.11.28", "--emergencia", "--salida", str(archivo_informe))
    assert r.returncode == 0
    assert "Despliegue de v2026.11.28 en produccion completado exitosamente" in r.stdout
    assert archivo_informe.exists()
    datos = json.loads(archivo_informe.read_text(encoding="utf-8"))
    assert datos["resultado"] == "ok"
    assert datos["tag"] == "v2026.11.28"
    assert datos["entorno"] == "produccion"


def _modo(ruta: Path) -> int:
    return ruta.stat().st_mode & 0o777


def test_el_dump_nace_sin_permisos_para_otros(local_deploy: _LocalDeployFixture):
    # El stub de mysqldump anota el modo del dump mientras todavía se está escribiendo.
    _escribir_stub(
        local_deploy.stubs / "mysqldump",
        f'stat -c "modo_dump %a" "{local_deploy.backups}"/*.sql.gz >> "$LOG"',
    )

    r = local_deploy.correr("v2026.11.28", umask=0o022)

    assert r.returncode == 0, r.stderr
    assert "modo_dump 600" in local_deploy.log.read_text(encoding="utf-8")
    assert _modo(local_deploy.backups / "deps_freeze_pre_deploy.txt") == 0o600


@pytest.mark.parametrize(("previo", "final"), [(None, 0o750), (0o775, 0o770)])
def test_el_directorio_de_backups_queda_sin_permisos_para_otros(local_deploy: _LocalDeployFixture, previo, final):
    local_deploy.backups.rmdir()
    if previo is not None:
        local_deploy.backups.mkdir()
        local_deploy.backups.chmod(previo)

    r = local_deploy.correr("v2026.11.28", umask=0o022)

    assert r.returncode == 0, r.stderr
    assert _modo(local_deploy.backups) == final


def test_un_umask_077_heredado_no_deja_ilegible_el_checkout(local_deploy: _LocalDeployFixture):
    (local_deploy.remoto / "nuevo.py").write_text("x = 1\n", encoding="utf-8")
    local_deploy._git("add", "nuevo.py")
    local_deploy._git("commit", "-m", "nuevo")
    local_deploy._git("tag", "v2026.11.29")
    local_deploy._git("checkout", "--detach", "v2026.11.28")

    r = local_deploy.correr("v2026.11.29", umask=0o077)

    assert r.returncode == 0, r.stderr
    assert _modo(local_deploy.remoto / "nuevo.py") == 0o644
