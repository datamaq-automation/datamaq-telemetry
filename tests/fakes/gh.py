"""tests/fakes/gh.py — gh falso para deploy-local.sh: responde las tres consultas del gate de CI (#216)."""

import shutil
from pathlib import Path

GIT_REAL = shutil.which("git") or "/usr/bin/git"


def escribir_stub_gh(
    stubs: Path, pr_head: str = "", arbol: str = "", conclusion: str = "success", salida: int = 0
) -> None:
    """Sin argumentos simula un CI verde: el head del PR es el commit consultado y su árbol, el real.

    `pr_head="-"` simula un commit sin PR. El stub corre con el repo desplegado como directorio actual.
    """
    head = 'sha="${2%/pulls}"; echo "${sha##*/}"'
    if pr_head:
        head = "echo" if pr_head == "-" else f'echo "{pr_head}"'
    arbol_cmd = f'echo "{arbol}"' if arbol else f'"{GIT_REAL}" rev-parse "${{2##*/}}^{{tree}}"'
    ruta = stubs / "gh"
    ruta.write_text(
        f"""#!/bin/bash
echo "gh $*" >> "$LOG"
[ {salida} -eq 0 ] || exit {salida}
case "$2" in
    */pulls) {head} ;;
    */git/commits/*) {arbol_cmd} ;;
    */actions/runs*) echo "{conclusion}" ;;
    *) exit 1 ;;
esac
""",
        encoding="utf-8",
    )
    ruta.chmod(0o755)
