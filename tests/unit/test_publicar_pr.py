"""tests/unit/test_publicar_pr.py — `scripts/publicar_pr.sh`: push a un remoto local real y `gh` simulado."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "publicar_pr.sh"

# Anota cada llamada y responde lo que el script obtendría después de aplicar `--jq`.
GH = """#!/usr/bin/env bash
echo "$*" >> "$GH_DIR/llamadas"
case "$1 $2" in
    "pr list") cat "$GH_DIR/pr" ;;
    "pr create") [ -e "$GH_DIR/create_falla" ] || echo 7 > "$GH_DIR/pr" ;;
    "pr view") git rev-parse "${GH_COMMIT:-HEAD}"; cat "$GH_DIR/checks" ;;
esac
"""


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@dataclass
class Entorno:
    repo: Path
    gh: Path

    def publicar(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        argumentos = args or ("--titulo", "feat: prueba", "--cuerpo", str(self.gh / "cuerpo.md"))
        entorno = {
            **os.environ,
            "PATH": f"{self.gh}:{os.environ['PATH']}",
            "GH_DIR": str(self.gh),
            "PUBLICAR_INTERVALO_S": "0",
            "PUBLICAR_INTENTOS": "2",
            "PUBLICAR_PAUSA_S": "0",
            **env,
        }
        return subprocess.run([str(SCRIPT), *argumentos], cwd=self.repo, env=entorno, capture_output=True, text=True)

    def checks(self, *conclusiones: str) -> None:
        (self.gh / "checks").write_text("".join(f"check:{c}\n" for c in conclusiones))

    def llamadas(self) -> str:
        archivo = self.gh / "llamadas"
        return archivo.read_text() if archivo.exists() else ""


@pytest.fixture
def entorno(tmp_path: Path) -> Entorno:
    repo, gh, remoto = tmp_path / "repo", tmp_path / "gh", tmp_path / "remoto.git"
    gh.mkdir()
    (gh / "gh").write_text(GH)
    (gh / "gh").chmod(0o755)
    (gh / "cuerpo.md").write_text("Cuerpo de prueba")
    (gh / "pr").write_text("")
    subprocess.run(["git", "init", "-q", "--bare", str(remoto)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "develop", str(repo)], check=True)
    _git(repo, "config", "user.name", "Prueba")
    _git(repo, "config", "user.email", "prueba@example.com")
    _git(repo, "config", "core.hooksPath", str(repo / ".hooks"))
    _git(repo, "remote", "add", "origin", str(remoto))
    (repo / "archivo.txt").write_text("uno")
    _git(repo, "add", "archivo.txt")
    _git(repo, "commit", "-qm", "inicial")
    _git(repo, "switch", "-qc", "feat/prueba")
    return Entorno(repo, gh)


def test_sube_abre_el_pr_a_develop_y_termina_bien_con_el_ci_verde(entorno: Entorno) -> None:
    entorno.checks("SUCCESS", "SKIPPED")
    res = entorno.publicar()
    assert res.returncode == 0, res.stderr
    assert "PR #7 con el CI en verde" in res.stdout
    assert _git(entorno.repo, "ls-remote", "--heads", "origin", "feat/prueba").split()[0] == _git(
        entorno.repo, "rev-parse", "HEAD"
    )
    creacion = next(linea for linea in entorno.llamadas().splitlines() if linea.startswith("pr create"))
    assert "--base develop --head feat/prueba" in creacion
    assert "pr merge" not in entorno.llamadas()


def test_reutiliza_el_pr_abierto(entorno: Entorno) -> None:
    (entorno.gh / "pr").write_text("9\n")
    entorno.checks("SUCCESS")
    res = entorno.publicar()
    assert (res.returncode, "PR #9" in res.stdout) == (0, True)
    assert "pr create" not in entorno.llamadas()


@pytest.mark.parametrize(
    ("conclusiones", "commit", "codigo", "texto"),
    [
        (("SUCCESS", "FAILURE"), "HEAD", 4, "checks en rojo"),
        (("CANCELLED", ""), "HEAD", 4, "checks en rojo"),
        (("SUCCESS", ""), "HEAD", 5, "último estado: espera"),
        ((), "HEAD", 5, "último estado: espera"),
        (("SUCCESS",), "HEAD~0^{tree}", 5, "último estado: otro-commit"),
    ],
)
def test_solo_el_verde_de_este_commit_termina_bien(
    entorno: Entorno, conclusiones: tuple[str, ...], commit: str, codigo: int, texto: str
) -> None:
    entorno.checks(*conclusiones)
    res = entorno.publicar(GH_COMMIT=commit)
    assert res.returncode == codigo, res.stdout + res.stderr
    assert texto in res.stderr


def test_un_hook_que_falla_no_abre_el_pr(entorno: Entorno) -> None:
    hook = entorno.repo / ".hooks" / "pre-push"
    hook.parent.mkdir()
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    assert entorno.publicar().returncode == 3
    assert entorno.llamadas() == ""


def test_si_no_se_puede_abrir_el_pr_lo_dice(entorno: Entorno) -> None:
    (entorno.gh / "create_falla").touch()
    res = entorno.publicar()
    assert (res.returncode, "No se pudo abrir el PR" in res.stderr) == (5, True)


@pytest.mark.parametrize("caso", ["develop", "main", "cambios", "separado", "sin_titulo", "sin_cuerpo", "opcion"])
def test_estado_o_uso_invalido_no_sube_nada(entorno: Entorno, caso: str) -> None:
    args: tuple[str, ...] = ()
    if caso in ("develop", "main"):
        _git(entorno.repo, "switch", "-qC", caso)
    elif caso == "separado":
        _git(entorno.repo, "switch", "-q", "--detach")
    elif caso == "cambios":
        (entorno.repo / "archivo.txt").write_text("dos")
    else:
        args = {
            "sin_titulo": ("--cuerpo", str(entorno.gh / "cuerpo.md")),
            "sin_cuerpo": ("--titulo", "feat: x", "--cuerpo", str(entorno.gh / "no-existe.md")),
            "opcion": ("--mergear",),
        }[caso]
    assert entorno.publicar(*args).returncode == 2
    assert _git(entorno.repo, "ls-remote", "origin") == ""
    assert entorno.llamadas() == ""
