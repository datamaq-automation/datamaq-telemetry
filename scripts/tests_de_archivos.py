"""scripts/tests_de_archivos.py — Tests que corresponden a los archivos tocados, para los controles previos al push.

Lee rutas por la entrada estándar y escribe archivos de test: los tocados y los que importan un módulo tocado. Un módulo
que usan muchos tests no los suma: esa cobertura es del CI, y el control previo tiene que ser rápido.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from pathlib import Path

MAXIMO_POR_MODULO = 6


def _es_test(ruta: str) -> bool:
    return ruta.startswith("tests/") and Path(ruta).name.startswith("test_") and ruta.endswith(".py")


def _importa(texto: str, modulo: str) -> bool:
    paquete, _, nombre = modulo.rpartition(".")
    directo = rf"(?:from|import)\s+{re.escape(modulo)}\b"
    desde_paquete = rf"from\s+{re.escape(paquete)}\s+import\s[^\n]*\b{re.escape(nombre)}\b"
    return re.search(f"{directo}|{desde_paquete}", texto) is not None


def elegir_tests(archivos: Iterable[str], raiz: Path = Path(".")) -> list[str]:
    rutas = [a.strip() for a in archivos if a.strip()]
    elegidos = {r for r in rutas if _es_test(r) and (raiz / r).exists()}
    modulos = [r[:-3].replace("/", ".") for r in rutas if r.startswith(("src/", "scripts/")) and r.endswith(".py")]
    if modulos:
        textos = {str(p.relative_to(raiz)): p.read_text(encoding="utf-8") for p in (raiz / "tests").rglob("test_*.py")}
        for modulo in modulos:
            importan = [ruta for ruta, texto in textos.items() if _importa(texto, modulo)]
            if len(importan) <= MAXIMO_POR_MODULO:
                elegidos.update(importan)
    return sorted(elegidos)


if __name__ == "__main__":
    for ruta in elegir_tests(sys.stdin):
        print(ruta)
