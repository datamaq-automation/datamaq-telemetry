"""scripts/verificar_markdown.py — Falla si un documento apunta a un archivo que no existe o si una spec no dice su estado.

Uso:
    .venv/bin/python scripts/verificar_markdown.py

Revisa los archivos versionados. Cuentan como mención los enlaces de los `.md` y los nombres `docs/….md` y
`specs/….md` escritos en cualquier archivo de texto. Lo que vive en otro repo lleva su nombre delante
(`app-datamaq/docs/x.md`); `decisions/` e `incidentes/` son siempre del repo orquestador. Las reglas están en
`CONTRIBUTING.md`.
"""

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

RAIZ = Path(__file__).resolve().parent.parent
ESTADOS_SPEC = ("en construcción", "aprobada", "en duda")
LINEAS_ENCABEZADO = 15
MAXIMO_BYTES = 2_000_000
# Nombres inventados que usan los docstrings y las pruebas de otros controles como ejemplo.
EJEMPLOS = frozenset(
    {
        "docs/x.md",
        "docs/CD.md",
        "docs/guia.md",
        "docs/sub/guia.md",
        "docs/arquitectura/clean.md",
        "specs/y.md",
        "specs/ingesta.md",
        "specs/done/modulo.md",
        "specs/done/feat.md",
    }
)
# Las pruebas de este control nombran documentos que no existen a propósito.
SIN_REVISAR = frozenset({"tests/unit/test_verificar_markdown.py"})

_ENLACE = re.compile(r"\[[^\]\n]*\]\(\s*<?([^)>\s]+)>?[^)\n]*\)")
_MENCION = re.compile(r"(?<![\w/.-])(?:\./)?((?:docs|specs)/[\w./-]*\w\.md)\b")
_ESTADO = re.compile(r"^>?\s*[-*]?\s*\*\*Estado:?\*\*:?\s*(.*)$")
_EXTERNO = re.compile(r"^(?:[a-z][a-z0-9+.-]*:|#|//)", re.IGNORECASE)


def archivos_versionados(raiz: Path) -> list[str]:
    salida = subprocess.run(["git", "ls-files", "-z"], cwd=raiz, capture_output=True, check=True).stdout
    return [nombre for nombre in salida.decode("utf-8").split("\0") if nombre]


def leer_texto(ruta: Path) -> str | None:
    """Contenido del archivo, o None si es binario, enorme o no está en el disco."""
    if not ruta.is_file() or ruta.stat().st_size > MAXIMO_BYTES:
        return None
    datos = ruta.read_bytes()
    return None if b"\0" in datos else datos.decode("utf-8", errors="replace")


def _sin_bloques_de_codigo(texto: str) -> str:
    """Vacía los bloques ``` sin mover los números de línea."""
    dentro, lineas = False, []
    for linea in texto.split("\n"):
        es_borde = linea.lstrip("> ").startswith("```")
        lineas.append("" if dentro or es_borde else linea)
        dentro = dentro != es_borde
    return "\n".join(lineas)


def _error_de_enlace(raiz: Path, archivo: str, destino: str) -> str | None:
    if destino.lower().startswith("file:"):
        return f"enlace a una ruta de una computadora: {destino}"
    if _EXTERNO.match(destino):
        return None
    ruta = unquote(destino.split("#", 1)[0].split("?", 1)[0])
    base = raiz if ruta.startswith("/") else (raiz / archivo).parent
    completa = (base / ruta.lstrip("/")).resolve()
    if not completa.is_relative_to(raiz.resolve()):
        return f"enlace fuera del repo: {destino}"
    return None if completa.exists() else f"enlace roto: {destino}"


def errores_de_referencias(raiz: Path, archivo: str, texto: str) -> list[str]:
    errores = []
    if archivo.endswith(".md"):
        for numero, linea in enumerate(_sin_bloques_de_codigo(texto).split("\n"), 1):
            for enlace in _ENLACE.finditer(linea):
                if error := _error_de_enlace(raiz, archivo, enlace.group(1)):
                    errores.append(f"{archivo}:{numero}: {error}")
    for numero, linea in enumerate(texto.split("\n"), 1):
        for mencion in _MENCION.finditer(linea):
            if mencion.group(1) not in EJEMPLOS and not (raiz / mencion.group(1)).exists():
                errores.append(f"{archivo}:{numero}: no existe {mencion.group(1)}")
    return errores


def error_de_estado(archivo: str, texto: str) -> str | None:
    for linea in texto.split("\n")[:LINEAS_ENCABEZADO]:
        if encontrado := _ESTADO.match(linea.strip()):
            if encontrado.group(1).lower().startswith(ESTADOS_SPEC):
                return None
            return f"{archivo}: estado no válido. Tiene que empezar con: {', '.join(ESTADOS_SPEC)}"
    return f"{archivo}: falta la línea «> **Estado:** …» en las primeras {LINEAS_ENCABEZADO}"


def verificar(raiz: Path, archivos: list[str]) -> list[str]:
    errores = []
    for archivo in archivos:
        if archivo in SIN_REVISAR or (texto := leer_texto(raiz / archivo)) is None:
            continue
        errores.extend(errores_de_referencias(raiz, archivo, texto))
        if archivo.startswith("specs/") and archivo.endswith(".md") and (error := error_de_estado(archivo, texto)):
            errores.append(error)
    return errores


def main() -> int:
    errores = verificar(RAIZ, archivos_versionados(RAIZ))
    for error in errores:
        print(f"❌ {error}")
    if errores:
        print(f"{len(errores)} problema(s) en la documentación. Reglas: CONTRIBUTING.md, «Documentación».")
        return 1
    print("✓ Documentación: sin enlaces rotos y todas las specs con estado.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
