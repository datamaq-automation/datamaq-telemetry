"""scripts/partes_de_tests.py — Reparte los archivos de test en N partes de duración parecida, para el CI.

Uso: python3 scripts/partes_de_tests.py 2/4 tests/unit tests/domain   → un archivo por línea

`tests/duraciones.json` solo sirve para equilibrar: un archivo que no figura ahí se reparte igual, con un peso chico. Ningún
archivo queda afuera ni se repite, y el reparto es el mismo en todos los jobs.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

DURACIONES = Path("tests/duraciones.json")
PESO_POR_DEFECTO = 2.0


def descubrir(directorios: Sequence[str]) -> list[str]:
    """Los mismos archivos que recolecta pytest en esos directorios."""
    encontrados = {str(p) for d in directorios for patron in ("test_*.py", "*_test.py") for p in Path(d).rglob(patron)}
    return sorted(encontrados)


def repartir(archivos: Sequence[str], total: int, duraciones: Mapping[str, float]) -> list[list[str]]:
    """Del más lento al más rápido, cada archivo va a la parte menos cargada."""
    partes: list[list[str]] = [[] for _ in range(total)]
    cargas = [0.0] * total
    for archivo in sorted(archivos, key=lambda a: (-duraciones.get(a, PESO_POR_DEFECTO), a)):
        menor = cargas.index(min(cargas))
        partes[menor].append(archivo)
        cargas[menor] += duraciones.get(archivo, PESO_POR_DEFECTO)
    return [sorted(p) for p in partes]


def main(argv: Sequence[str]) -> int:
    parte, total = (int(x) for x in argv[0].split("/"))
    if not 1 <= parte <= total:
        sys.stderr.write(f"Parte inválida: {argv[0]}\n")
        return 2
    duraciones = json.loads(DURACIONES.read_text(encoding="utf-8")) if DURACIONES.exists() else {}
    for archivo in repartir(descubrir(argv[1:]), total, duraciones)[parte - 1]:
        print(archivo)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
