"""tests/unit/test_deploy_local.py — Tests unitarios para scripts/deploy-local.sh (#400, DEV-1)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from scripts.verificar_politica_pr import _entorno_sin_git_de_hook
from tests.fakes.gh import escribir_stub_gh

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "deploy-local.sh"
GIT_REAL = shutil.which("git") or "/usr/bin/git"
EMERGENCIA = ("--emergencia", "--incidente", "INC-1")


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
        _escribir_stub(self.stubs / "mysqldump", 'echo "mysqldump $*" >> "$LOG"\necho "-- Dump completed"')
        _escribir_stub(self.stubs / "mysql", 'echo "mysql $*" >> "$LOG"\ncat > /dev/null')
        escribir_stub_gh(self.stubs)

        # Stubs del venv
        _escribir_stub(
            self.venv / "pip",
            'echo "pip $*" >> "$LOG"\n[[ -n "${DEPS_ROLLBACK_FALLAN:-}" && "$*" == *deps_freeze* ]] && exit 1\nexit 0',
        )
        _escribir_stub(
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
if [[ "$*" == *certificar_deploy* ]]; then
    salida="${@: -1}"
    echo '{"comprobaciones": {"health_ready": {"ok": true}, "health_build": {"ok": true, "commit": "abc1234"}}}' > "$salida"
    [ -n "${CERT_FALLA:-}" ] && exit 1
    exit 0
fi
exit 0
""",
        )
        _escribir_stub(self.venv / "alembic", 'echo "alembic $*" >> "$LOG"\ntouch "$LOG.migrado"')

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
    r = local_deploy.correr("v2026.11.28", *EMERGENCIA, DEPLOY_GH_BIN="gh-inexistente")
    assert "MODO EMERGENCIA ACTIVO" in r.stdout
    assert "gh no está disponible" not in r.stderr


def test_fallo_de_import_aborta_y_no_reinicia(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("v2026.11.28", *EMERGENCIA, IMPORT_FALLA="1")
    assert r.returncode != 0
    assert "verificación de importación falló" in r.stderr
    assert "sudo systemctl restart svc-test" not in local_deploy.llamadas


def test_deploy_exitoso_genera_informe_json(local_deploy: _LocalDeployFixture, tmp_path: Path):
    archivo_informe = tmp_path / "informe.json"
    r = local_deploy.correr("v2026.11.28", *EMERGENCIA, "--salida", str(archivo_informe))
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
        f'stat -c "modo_dump %a" "{local_deploy.backups}"/*.sql.gz >> "$LOG"\necho "-- Dump"',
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


def _preparar_tag_nuevo(fixture: _LocalDeployFixture) -> None:
    """Publica v2026.11.29 (agrega nuevo.py) y deja desplegado v2026.11.28."""
    (fixture.remoto / "nuevo.py").write_text("x = 1\n", encoding="utf-8")
    fixture._git("add", "nuevo.py")
    fixture._git("commit", "-m", "nuevo")
    fixture._git("tag", "v2026.11.29")
    fixture._git("checkout", "--detach", "v2026.11.28")


@pytest.mark.parametrize(
    ("archivo", "preparar"),
    [
        ("version.txt", ()),  # modificado sin agregar
        ("version.txt", ("add", "version.txt")),  # en el índice
        ("nuevo.py", ()),  # sin seguimiento, y el tag trae un archivo con esa ruta
    ],
)
@pytest.mark.parametrize("extra", [(), EMERGENCIA])
def test_con_el_arbol_sucio_aborta_sin_descartar_nada(local_deploy: _LocalDeployFixture, archivo, preparar, extra):
    _preparar_tag_nuevo(local_deploy)
    (local_deploy.remoto / archivo).write_text("cambio local\n", encoding="utf-8")
    if preparar:
        local_deploy._git(*preparar)

    r = local_deploy.correr("v2026.11.29", *extra)

    assert r.returncode == 1
    assert archivo in r.stderr
    assert (local_deploy.remoto / archivo).read_text(encoding="utf-8") == "cambio local\n"
    assert "systemctl" not in local_deploy.log.read_text(encoding="utf-8")


def test_un_archivo_sin_seguimiento_que_no_choca_no_bloquea(local_deploy: _LocalDeployFixture):
    (local_deploy.remoto / "nota-operativa.txt").write_text("x\n", encoding="utf-8")

    r = local_deploy.correr("v2026.11.28")

    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize(
    "args", [("--emergencia",), ("--emergencia", "--incidente"), ("--emergencia", "--incidente", "--restaurar-dump")]
)
def test_emergencia_sin_incidente_aborta(local_deploy: _LocalDeployFixture, args):
    r = local_deploy.correr("v2026.11.28", *args)

    assert r.returncode == 1
    assert "--incidente" in r.stderr
    assert "systemctl" not in local_deploy.log.read_text(encoding="utf-8")


def test_el_incidente_queda_en_el_informe(local_deploy: _LocalDeployFixture, tmp_path: Path):
    informe = tmp_path / "informe.json"

    r = local_deploy.correr("v2026.11.28", *EMERGENCIA, "--salida", str(informe))

    assert r.returncode == 0, r.stderr
    assert json.loads(informe.read_text(encoding="utf-8"))["incidente"] == "INC-1"


@pytest.mark.parametrize("extra", [(), EMERGENCIA])
def test_el_token_de_github_no_llega_a_los_pasos_posteriores_al_gate(local_deploy: _LocalDeployFixture, extra):
    _escribir_stub(
        local_deploy.stubs / "mysqldump",
        'echo "dump token=${GH_TOKEN:-}${GITHUB_TOKEN:-}fin" >> "$LOG"\necho "-- Dump"',
    )
    _escribir_stub(local_deploy.stubs / "sudo", 'echo "sudo token=${GH_TOKEN:-}${GITHUB_TOKEN:-}fin" >> "$LOG"')

    r = local_deploy.correr("v2026.11.28", *extra, GH_TOKEN="secreto-1", GITHUB_TOKEN="secreto-2")

    assert r.returncode == 0, r.stderr
    registro = local_deploy.log.read_text(encoding="utf-8")
    assert "dump token=fin" in registro
    assert "sudo token=fin" in registro
    assert "secreto" not in registro


def test_el_dump_no_pide_tablespaces(local_deploy: _LocalDeployFixture):
    # El usuario de BD no tiene el privilegio PROCESS: sin esta opción mysqldump falla y el deploy se revierte.
    r = local_deploy.correr("v2026.11.28")

    assert r.returncode == 0, r.stderr
    registro = local_deploy.log.read_text(encoding="utf-8")
    assert "--no-tablespaces" in next(linea for linea in registro.splitlines() if linea.startswith("mysqldump "))


def _sin_cambios_en_el_servicio(fixture: _LocalDeployFixture) -> None:
    registro = fixture.log.read_text(encoding="utf-8")
    assert "systemctl" not in registro
    assert "pip install" not in registro


@pytest.mark.parametrize(
    ("stub", "cuerpo", "motivo"),
    [
        ("mysqldump", "exit 0", "vacío"),
        ("mysqldump", "exit 3", "Fallo al generar el backup"),
        ("gzip", '[ "$1" = "-t" ] && exit 1\nexec /usr/bin/gzip "$@"', "corrupto"),
    ],
)
def test_sin_un_dump_valido_aborta_antes_de_tocar_nada(local_deploy: _LocalDeployFixture, stub, cuerpo, motivo):
    _escribir_stub(local_deploy.stubs / stub, cuerpo)

    r = local_deploy.correr("v2026.11.28")

    assert r.returncode == 1
    assert motivo in r.stderr
    assert list(local_deploy.backups.glob("*.sql.gz")) == []
    _sin_cambios_en_el_servicio(local_deploy)


def test_sin_credenciales_de_base_no_hay_deploy(local_deploy: _LocalDeployFixture):
    (local_deploy.remoto / ".env").write_text("DB_HOST=127.0.0.1\n", encoding="utf-8")
    local_deploy._git("commit", "-am", "sin credenciales")
    local_deploy._git("tag", "-f", "v2026.11.28")

    r = local_deploy.correr("v2026.11.28", *EMERGENCIA)

    assert r.returncode == 1
    assert "backup" in r.stderr
    _sin_cambios_en_el_servicio(local_deploy)


def test_exige_quien_confirma(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("v2026.11.28", confirmado=False)

    assert r.returncode == 1
    assert "--confirmado-por" in r.stderr
    _sin_cambios_en_el_servicio(local_deploy)


def test_si_no_puede_consultar_migraciones_no_reinicia(local_deploy: _LocalDeployFixture):
    r = local_deploy.correr("v2026.11.28", MIG_CHECK_FALLA="1")

    assert r.returncode == 1
    assert "migraciones" in r.stderr
    assert "systemctl restart" not in local_deploy.log.read_text(encoding="utf-8")


def _informe_valido(ruta: Path) -> dict:
    esquema = json.loads((SCRIPT.parents[1] / "specs/schemas/deploy_informe.schema.json").read_text(encoding="utf-8"))
    informe = json.loads(ruta.read_text(encoding="utf-8"))
    Draft202012Validator(esquema, format_checker=Draft202012Validator.FORMAT_CHECKER).validate(informe)
    return informe


@pytest.mark.parametrize(("extra", "modo", "ci_verde"), [((), "normal", True), (EMERGENCIA, "emergencia", False)])
def test_informe_cumple_el_esquema_con2(local_deploy: _LocalDeployFixture, tmp_path: Path, extra, modo, ci_verde):
    destino = tmp_path / "informe.json"

    r = local_deploy.correr("v2026.11.28", *extra, "--salida", str(destino), CON_MIGRACIONES="1")

    assert r.returncode == 0, r.stderr
    informe = _informe_valido(destino)
    assert (informe["modo"], informe["ci_verde"], informe["confirmado_por"]) == (modo, ci_verde, "dueño")
    assert informe["migraciones_aplicadas"] == ["bbb", "ccc"]
    assert (informe["alembic_current"], informe["alembic_head"]) == ("ccc", "ccc")
    assert (informe["health_ready"], informe["health_build_commit"]) == (True, "abc1234")
    assert informe["rollback"] == {"ejecutado": False, "tipo": None, "motivo": None}
    dump = Path(informe["backup"]["ruta"])
    assert dump.is_absolute()
    assert informe["backup"] == {"ruta": str(dump), "tamano_bytes": dump.stat().st_size, "integro": True}


@pytest.mark.parametrize(("extra", "tipo"), [((), "codigo"), (("--restaurar-dump",), "ambos")])
def test_informe_de_rollback_cumple_el_esquema_con2(local_deploy: _LocalDeployFixture, tmp_path: Path, extra, tipo):
    destino = tmp_path / "informe.json"

    r = local_deploy.correr("v2026.11.28", *extra, "--salida", str(destino), CON_MIGRACIONES="1", CERT_FALLA="1")

    assert r.returncode == 1
    informe = _informe_valido(destino)
    assert informe["rollback"]["ejecutado"] is True
    assert informe["rollback"]["tipo"] == tipo
    assert "certificación" in informe["rollback"]["motivo"]
    assert informe["resultado"] == "rollback"
    assert informe["restauracion_base"] == ("ok" if extra else None)
    assert informe["rollback_errores"] == []


def test_el_informe_escapa_texto_libre(local_deploy: _LocalDeployFixture, tmp_path: Path):
    destino = tmp_path / "informe.json"
    motivo = 'broker "caído"\ny \\ barra'

    r = local_deploy.correr("v2026.11.28", *EMERGENCIA, "--motivo-emergencia", motivo, "--salida", str(destino))

    assert r.returncode == 0, r.stderr
    assert _informe_valido(destino)["motivo_emergencia"] == motivo


@pytest.mark.parametrize(("stub", "cuerpo"), [("mysql", "cat > /dev/null\nexit 1"), ("gunzip", "exit 1")])
def test_una_restauracion_fallida_queda_en_el_informe_y_en_la_salida(
    local_deploy: _LocalDeployFixture, tmp_path: Path, stub, cuerpo
):
    _escribir_stub(local_deploy.stubs / stub, cuerpo)
    destino = tmp_path / "informe.json"

    r = local_deploy.correr(
        "v2026.11.28", "--restaurar-dump", "--salida", str(destino), CON_MIGRACIONES="1", CERT_FALLA="1"
    )

    assert r.returncode == 3, r.stderr
    assert "restauración" in r.stderr
    informe = _informe_valido(destino)
    assert (informe["restauracion_base"], informe["rollback"]["tipo"], informe["tipo_rollback"]) == (
        "fallida",
        "codigo",
        "codigo",
    )
    assert "certificación" in informe["rollback"]["motivo"]
    assert "a medio restaurar" in informe["rollback"]["motivo"]
    # El resto de la vuelta atrás se completa igual.
    assert local_deploy.log.read_text(encoding="utf-8").count("systemctl restart") == 2


# El checkout hacia adelante usa el tag; el del rollback, el hash del commit anterior.
_GIT_SIN_VUELTA_ATRAS = (
    'if [ "$1" = checkout ] && [[ "${@: -1}" =~ ^[0-9a-f]{40}$ ]]; then echo "no se pudo" >&2; exit 1; fi\n'
    'exec /usr/bin/git "$@"'
)
# El primer reinicio es el del deploy; el segundo, el del rollback.
_SUDO_SIN_SEGUNDO_REINICIO = 'echo "sudo $*" >> "$LOG"\n[ "$(grep -c "systemctl restart" "$LOG")" -lt 2 ]'


@pytest.mark.parametrize(
    ("stubs", "extra", "tipo", "tipo_anterior", "errores"),
    [
        ({"git": _GIT_SIN_VUELTA_ATRAS}, (), None, None, ["git checkout"]),
        ({"git": _GIT_SIN_VUELTA_ATRAS}, ("--restaurar-dump",), "base", "dump", ["git checkout"]),
        ({"sudo": _SUDO_SIN_SEGUNDO_REINICIO}, (), "codigo", "codigo", ["systemctl restart"]),
        (
            {"git": _GIT_SIN_VUELTA_ATRAS, "sudo": _SUDO_SIN_SEGUNDO_REINICIO},
            (),
            None,
            None,
            ["git checkout", "systemctl restart"],
        ),
    ],
)
def test_un_rollback_incompleto_queda_en_el_informe_y_en_la_salida(
    local_deploy: _LocalDeployFixture, tmp_path: Path, stubs, extra, tipo, tipo_anterior, errores
):
    for nombre, cuerpo in stubs.items():
        _escribir_stub(local_deploy.stubs / nombre, cuerpo)
    destino = tmp_path / "informe.json"

    r = local_deploy.correr("v2026.11.28", *extra, "--salida", str(destino), CON_MIGRACIONES="1", CERT_FALLA="1")

    assert r.returncode == 3, r.stderr
    informe = _informe_valido(destino)
    assert informe["rollback"]["ejecutado"] is True
    assert (informe["rollback"]["tipo"], informe["tipo_rollback"]) == (tipo, tipo_anterior)
    assert len(informe["rollback_errores"]) == len(errores)
    for esperado, registrado in zip(errores, informe["rollback_errores"], strict=True):
        assert esperado in registrado
        assert registrado in informe["rollback"]["motivo"]
        assert registrado in r.stderr
    # Un paso fallido no corta los siguientes.
    assert local_deploy.log.read_text(encoding="utf-8").count("systemctl restart") == 2


@pytest.mark.parametrize(
    ("entorno", "orden", "aplicadas"),
    [
        ({}, "restart", []),
        ({"CON_MIGRACIONES": "1"}, "restart", ["bbb", "ccc"]),
        ({"CON_MIGRACIONES": "1", "DDL_EXCLUSIVA": "true"}, "start", ["bbb", "ccc"]),
    ],
)
def test_un_arranque_fallido_del_deploy_revierte_e_informa(
    local_deploy: _LocalDeployFixture, tmp_path: Path, entorno, orden, aplicadas
):
    # Falla solo el arranque del deploy; el reinicio del rollback funciona.
    _escribir_stub(
        local_deploy.stubs / "sudo",
        'echo "sudo $*" >> "$LOG"\n'
        '[[ "$2" == start || "$2" == restart ]] && [ ! -f "$LOG.fallo" ] && touch "$LOG.fallo" && exit 1\n'
        "exit 0",
    )
    destino = tmp_path / "informe.json"

    r = local_deploy.correr("v2026.11.28", "--salida", str(destino), **entorno)

    assert r.returncode == 1, r.stderr
    informe = _informe_valido(destino)
    assert informe["resultado"] == "rollback"
    assert f"systemctl {orden}" in informe["rollback"]["motivo"]
    assert informe["rollback_errores"] == []
    assert informe["migraciones_aplicadas"] == aplicadas
    llamadas = local_deploy.log.read_text(encoding="utf-8").splitlines()
    assert [linea.split()[2] for linea in llamadas if linea.startswith("sudo ")][-2:] == [orden, "restart"]


def test_dependencias_no_restauradas_con_pip_quedan_en_el_informe(local_deploy: _LocalDeployFixture, tmp_path: Path):
    destino = tmp_path / "informe.json"

    r = local_deploy.correr("v2026.11.28", "--salida", str(destino), CERT_FALLA="1", DEPS_ROLLBACK_FALLAN="1")

    _verificar_dependencias_no_restauradas(local_deploy, r, destino, "pip install")


def test_dependencias_no_restauradas_con_pip_sync_quedan_en_el_informe(
    local_deploy: _LocalDeployFixture, tmp_path: Path
):
    # La primera sincronización es la del deploy; la segunda, la del rollback.
    _escribir_stub(
        local_deploy.venv / "pip-sync", 'echo "pip-sync $*" >> "$LOG"\n[ "$(grep -c "^pip-sync" "$LOG")" -lt 2 ]'
    )
    destino = tmp_path / "informe.json"

    r = local_deploy.correr("v2026.11.28", "--salida", str(destino), CERT_FALLA="1")

    _verificar_dependencias_no_restauradas(local_deploy, r, destino, "pip-sync")


def _verificar_dependencias_no_restauradas(fixture, r, destino: Path, herramienta: str):
    assert r.returncode == 3, r.stderr
    informe = _informe_valido(destino)
    [error] = informe["rollback_errores"]
    assert "dependencias" in error
    assert herramienta in error
    assert error in informe["rollback"]["motivo"]
    assert informe["rollback"]["tipo"] == "codigo"
    # El servicio se reinicia igual.
    assert fixture.log.read_text(encoding="utf-8").count("systemctl restart") == 2
