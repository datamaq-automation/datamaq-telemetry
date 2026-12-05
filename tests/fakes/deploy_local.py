"""tests/fakes/deploy_local.py — Entorno de prueba de scripts/deploy-local.sh: repo git, venv y comandos falsos."""

import json
import shutil
import subprocess
from pathlib import Path

from jsonschema import Draft202012Validator

from scripts.verificar_politica_pr import _entorno_sin_git_de_hook
from tests.fakes.gh import escribir_stub_gh

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy-local.sh"
GIT_REAL = shutil.which("git") or "/usr/bin/git"


def escribir_stub(ruta: Path, cuerpo: str) -> None:
    ruta.write_text("#!/bin/bash\n" + cuerpo + "\n", encoding="utf-8")
    ruta.chmod(0o755)


class DespliegueLocal:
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
        escribir_stub(self.stubs / "sudo", 'echo "sudo $*" >> "$LOG"')
        escribir_stub(self.stubs / "systemctl", 'echo "systemctl $*" >> "$LOG"')
        escribir_stub(self.stubs / "mysqldump", 'echo "mysqldump $*" >> "$LOG"\necho "-- Dump completed"')
        escribir_stub(self.stubs / "mysql", 'echo "mysql $*" >> "$LOG"\ncat > /dev/null')
        escribir_stub_gh(self.stubs)

        # Stubs del venv
        escribir_stub(
            self.venv / "pip",
            'echo "pip $*" >> "$LOG"\n[[ "$1" == freeze && -n "${PIP_FREEZE_FALLA:-}" ]] && exit 1\n[[ "$1" == freeze ]] && printf "%b" "${PIP_FREEZE:-}"\n[[ -n "${DEPS_ROLLBACK_FALLAN:-}" && "$*" == *deps_freeze* ]] && exit 1\nexit 0',
        )
        escribir_stub(
            self.venv / "python",
            """
if [[ "$*" == *import*src.main* ]]; then
    [ -n "${IMPORT_FALLA:-}" ] && exit 1
    exit 0
fi
if [[ "$*" == *check_pending_migrations* ]]; then
    [ -n "${MIG_CHECK_FALLA:-}" ] && exit 2
    if [ -n "${CON_MIGRACIONES:-}" ] && [ ! -f "$LOG.migrado" ]; then
        echo '{"current_revision": "aaa", "head_revisions": ["ccc"], "pending_count": 2, "requires_exclusive_ddl": '"${DDL_EXCLUSIVA:-false}"', "pending_revisions": [{"revision": "ccc"}, {"revision": "bbb"}]}'
    else
        echo '{"current_revision": "ccc", "head_revisions": ["ccc"], "pending_count": 0, "requires_exclusive_ddl": false, "pending_revisions": []}'
    fi
    exit 0
fi
if [[ "$*" == *smoke_post_deploy* ]]; then
    echo "smoke $2 $3 $4" >> "$LOG"
    [ -n "${SMOKE_FALLA:-}" ] && exit 1
    exit 0
fi
if [[ "$*" == *certificar_deploy* ]]; then
    [ -n "${PYTHON_REAL:-}" ] && exec "$PYTHON_REAL" "$@"
    salida="${@: -1}"
    echo '{"comprobaciones": {"health_ready": {"ok": true}, "health_build": {"ok": true, "commit": "abc1234"}}}' > "$salida"
    [ -n "${CERT_FALLA:-}" ] && exit 1
    exit 0
fi
exit 0
""",
        )
        escribir_stub(
            self.venv / "alembic",
            'echo "alembic $*" >> "$LOG"\n'
            '[[ "$1" == current || "$1" == heads ]] && echo "d3e4f5a6b7c8 (head)" && exit 0\n'
            'touch "$LOG.migrado"',
        )

        # Repo git real en self.remoto. Cada llamada usa cwd=self.remoto y levanta el stderr si falla (#400).
        self._git("init", "-b", "main")
        # Aislamiento: git debe resolver el repo de self.remoto y no uno externo (p. ej. el del proyecto).
        raiz = Path(self._git("rev-parse", "--show-toplevel").strip()).resolve()
        assert raiz == self.remoto.resolve(), f"git resuelve otro repo: {raiz} (esperado {self.remoto})"
        self._git("config", "user.name", "Test")
        self._git("config", "user.email", "test@test.local")

        (self.remoto / "version.txt").write_text("v1", encoding="utf-8")
        (self.remoto / "scripts").mkdir()
        for nombre in ("check_pending_migrations.py", "certificar_deploy.py"):
            (self.remoto / "scripts" / nombre).write_text("# stub\n", encoding="utf-8")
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

    def correr(
        self, *args: str, umask: int = -1, confirmado: bool = True, **env_vars: str
    ) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": f"{self.stubs}:{self.venv}:/usr/bin:/bin",
            "LOG": str(self.log),
            "DEPLOY_REMOTE_DIR": str(self.remoto),
            "DEPLOY_SERVICE_NAME": "svc-test",
            "DEPLOY_BACKUP_DIR": str(self.backups),
        }
        env.update(env_vars)
        cmd = ["bash", str(SCRIPT), *list(args)]
        if confirmado:
            cmd[2:2] = ["--confirmado-por", "dueño"]
        return subprocess.run(cmd, cwd=self.remoto, env=env, capture_output=True, text=True, umask=umask)

    @property
    def llamadas(self) -> list[str]:
        if not self.log.exists():
            return []
        return [linea.strip() for linea in self.log.read_text(encoding="utf-8").splitlines() if linea.strip()]


def informe_valido(ruta: Path) -> dict:
    esquema = json.loads((SCRIPT.parents[1] / "specs/schemas/deploy_informe.schema.json").read_text(encoding="utf-8"))
    informe = json.loads(ruta.read_text(encoding="utf-8"))
    Draft202012Validator(esquema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(informe)
    return informe
