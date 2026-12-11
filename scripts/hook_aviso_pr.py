#!/usr/bin/env python3
"""scripts/hook_aviso_pr.py — Aviso de la política de PR antes de `gh pr create` (CI-8, #213).

Hook `PreToolUse` de Claude Code para la herramienta Bash. Corre las mismas verificaciones que el CI
(`verificar_politica_pr.py`) y, si alguna fallaría, se lo informa al agente. Nunca bloquea: siempre sale
con código 0, y ante cualquier problema propio (git, argumentos, JSON) no dice nada.

El aviso va como `hookSpecificOutput.additionalContext` por stdout: lo que un hook escribe en stderr
con código 0 no le llega al agente.
"""

from __future__ import annotations

import json
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path

_RAIZ = str(Path(__file__).resolve().parents[1])
if _RAIZ not in sys.path:
    sys.path.insert(0, _RAIZ)

from scripts.verificar_politica_pr import REPO, evaluar, leer_commits, leer_numstat  # noqa: E402

_SEPARADORES = {";", "&&", "||", "|", "&", "(", ")"}


def argumentos_gh_pr_create(comando: str) -> list[str] | None:
    """Argumentos de la primera invocación real de `gh pr create`; `None` si el comando no la tiene."""
    lector = shlex.shlex(comando, posix=True, punctuation_chars=True)
    lector.whitespace_split = True
    try:
        piezas = list(lector)
    except ValueError:  # comillas sin cerrar (p. ej. un heredoc): se corta por espacios.
        piezas = comando.split()
    for i in range(len(piezas) - 2):
        if piezas[i : i + 3] != ["gh", "pr", "create"]:
            continue
        argumentos: list[str] = []
        for pieza in piezas[i + 3 :]:
            if pieza in _SEPARADORES:
                break
            argumentos.append(pieza)
        return argumentos
    return None


def _opcion(argumentos: list[str], *nombres: str) -> str:
    for i, pieza in enumerate(argumentos):
        if pieza in nombres and i + 1 < len(argumentos):
            return argumentos[i + 1]
        for nombre in nombres:
            if nombre.startswith("--") and pieza.startswith(f"{nombre}="):
                return pieza.split("=", 1)[1]
    return ""


def _cuerpo(argumentos: list[str], cwd: str) -> str:
    archivo = _opcion(argumentos, "--body-file", "-F")
    if archivo and archivo != "-":
        return (Path(cwd) / archivo).read_text(encoding="utf-8")
    return _opcion(argumentos, "--body", "-b")


def _leer_rango(base: str, head: str, cwd: str):
    """Compara contra la rama remota, como el CI; si no existe, contra la referencia tal cual."""
    refs = [base] if base.startswith("origin/") else [f"origin/{base}", base]
    for ref in refs[:-1]:
        try:
            return leer_commits(ref, head, cwd), leer_numstat(ref, head, cwd)
        except Exception:
            continue
    return leer_commits(refs[-1], head, cwd), leer_numstat(refs[-1], head, cwd)


def aviso_para(evento: dict) -> str | None:
    """Texto del aviso para un evento `PreToolUse`, o `None` si no hay nada que advertir."""
    argumentos = argumentos_gh_pr_create(str((evento.get("tool_input") or {}).get("command", "")))
    if argumentos is None:
        return None
    repo = _opcion(argumentos, "--repo", "-R")
    if repo and "$" not in repo and not repo.endswith(REPO):
        return None
    cwd = str(evento.get("cwd") or _RAIZ)
    base = _opcion(argumentos, "--base", "-B") or "develop"
    head = _opcion(argumentos, "--head", "-H") or "HEAD"
    commits, numstat = _leer_rango(base, head, cwd)
    ahora = datetime.now(timezone.utc)
    informe = evaluar(commits, numstat, _cuerpo(argumentos, cwd), head, ahora, ahora, 0.0)
    if not informe["fallidos"]:
        return None
    detalles = "\n".join(f"- {f['nombre']}: {f['detalle']}" for f in informe["fallidos"])
    return f"Política de PR (CI-8): el check del CI fallaría en este PR contra {base}.\n{detalles}"


def main() -> int:
    try:
        aviso = aviso_para(json.load(sys.stdin))
    except Exception:
        return 0
    if aviso:
        salida = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": aviso}}
        print(json.dumps(salida, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
