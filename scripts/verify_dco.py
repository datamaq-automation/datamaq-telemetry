"""scripts/verify_dco.py — Verifica que los commits de un rango incluyan Signed-off-by (DCO 1.1)."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

PATRON_DCO = re.compile(r"^Signed-off-by:\s+.+\s+<[^@\s]+@[^@\s]+\.[^@\s]+>$", re.MULTILINE)


def validar_mensaje_dco(mensaje: str) -> bool:
    """Retorna True si el mensaje de commit contiene una línea Signed-off-by válida."""
    return bool(PATRON_DCO.search(mensaje))


def verificar_rango_commits(base: str, head: str = "HEAD") -> list[str]:
    """Retorna lista de errores para commits no-merge sin Signed-off-by en base..head."""
    hashes_raw = subprocess.check_output(
        ["git", "rev-list", "--no-merges", f"{base}..{head}"],
        text=True,
    )
    errores: list[str] = []
    for sha in hashes_raw.splitlines():
        sha = sha.strip()
        if not sha:
            continue
        mensaje = subprocess.check_output(["git", "log", "-1", "--pretty=%B", sha], text=True)
        if not validar_mensaje_dco(mensaje):
            resumen = mensaje.splitlines()[0] if mensaje.splitlines() else "(sin mensaje)"
            errores.append(f"{sha[:8]}: falta 'Signed-off-by: Nombre <email>' -> {resumen}")
    return errores


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida Developer Certificate of Origin (DCO 1.1) en commits.")
    parser.add_argument("--base", required=True, help="Referencia base (ej. origin/develop)")
    parser.add_argument("--head", default="HEAD", help="Referencia cabeza (default: HEAD)")
    args = parser.parse_args()

    errores = verificar_rango_commits(args.base, args.head)
    if errores:
        print("❌ Commits sin firma DCO (Signed-off-by):", file=sys.stderr)
        for err in errores:
            print(f"  - {err}", file=sys.stderr)
        print("Solución: usa `git commit -s` (o `git rebase --signoff`).", file=sys.stderr)
        return 1

    print("✅ Todos los commits cumplen DCO (Signed-off-by)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
