"""scripts/es_solo_documentacion.py

Determina si una lista de archivos modificados contiene únicamente documentación o specs,
permitiendo saltear el Gauntlet pesado de CI / pre-push (#379).

Regla unificada (GAU-2):
Un conjunto de cambios es salteable SI Y SOLO SI:
1. La lista no está vacía.
2. Cada archivo modificado coincide con:
   - ^docs/
   - ^specs/
   - \\.md$
Cualquier otro archivo (ej: tests/fixtures/*, pyrightconfig.json, .githooks/*, alembic.ini, .py, .sh, etc.)
obliga a ejecutar el Gauntlet completo.

Uso:
- Como módulo:
    from scripts.es_solo_documentacion import es_solo_documentacion
    es_salteable = es_solo_documentacion(["docs/x.md", "README.md"])
- Como CLI:
    echo "docs/x.md" | python3 scripts/es_solo_documentacion.py
    python3 scripts/es_solo_documentacion.py docs/x.md specs/y.md
    (Exit code 0 si es solo documentación, 1 si requiere Gauntlet completo)
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable

PATRONES_SALTEABLES: tuple[re.Pattern[str], ...] = (
    re.compile(r"^docs/"),
    re.compile(r"^specs/"),
    re.compile(r"\.md$"),
)


def es_archivo_salteable(ruta: str) -> bool:
    """Retorna True si un archivo es considerado únicamente documentación o especificación."""
    ruta_limpia = ruta.strip()
    if not ruta_limpia:
        return False
    return any(patron.search(ruta_limpia) is not None for patron in PATRONES_SALTEABLES)


def es_solo_documentacion(archivos: Iterable[str]) -> bool:
    """Retorna True si la lista de archivos no está vacía y todos son salteables."""
    lista = [a.strip() for a in archivos if a.strip()]
    if not lista:
        return False
    return all(es_archivo_salteable(a) for a in lista)


def main() -> int:
    archivos: list[str] = []
    if len(sys.argv) > 1:
        archivos = sys.argv[1:]
    elif not sys.stdin.isatty():
        archivos = [line.strip() for line in sys.stdin if line.strip()]

    if es_solo_documentacion(archivos):
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
