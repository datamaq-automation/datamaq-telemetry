"""scripts/verify_licenses.py — Verificación de compatibilidad de licencias con AGPL-3.0-or-later."""

from __future__ import annotations

import importlib.metadata as md
import sys
from pathlib import Path

PATRONES_INCOMPATIBLES: tuple[str, ...] = (
    "gpl-2.0-only",
    "gplv2 only",
    "sspl",
    "commons clause",
    "busl",
    "bsl-1",
    "wtfpl",
)

# Paquetes con clasificadores históricos ambiguos en PyPI pero licencia OSI válida verificada.
EXCEPCIONES_CLASSIFIER: frozenset[str] = frozenset({"qrcode"})


def evaluar_distribucion(
    nombre: str,
    lic_expr: str,
    lic_raw: str,
    classifiers: list[str],
) -> str | None:
    """Retorna motivo de incompatibilidad si la dependencia viola AGPL-3.0-or-later, o None si es válida."""
    texto_unificado = " | ".join([lic_expr, lic_raw, *classifiers]).lower()

    for patron in PATRONES_INCOMPATIBLES:
        if patron in texto_unificado:
            return f"{nombre}: licencia potencialmente incompatible ({patron})"

    if "proprietary" in texto_unificado and nombre.lower() not in EXCEPCIONES_CLASSIFIER:
        if "bsd" not in texto_unificado and "mit" not in texto_unificado and "apache" not in texto_unificado:
            return f"{nombre}: declarada como propietaria sin licencia OSI dual"

    return None


def verificar_spdx_en_src(raiz: Path = Path("src")) -> list[str]:
    """Verifica que cualquier cabecera SPDX-License-Identifier en src/ sea AGPL-3.0-or-later."""
    errores: list[str] = []
    if not raiz.exists():
        return errores

    for archivo in sorted(raiz.rglob("*.py")):
        if archivo.name == "__init__.py" and archivo.stat().st_size == 0:
            continue
        primeras_lineas = archivo.read_text(encoding="utf-8", errors="ignore").splitlines()[:5]
        for linea in primeras_lineas:
            if "SPDX-License-Identifier:" in linea and "AGPL-3.0-or-later" not in linea:
                errores.append(f"{archivo}: cabecera SPDX distinta de AGPL-3.0-or-later -> {linea.strip()}")
    return errores


def verificar_entorno() -> list[str]:
    """Audita todas las distribuciones instaladas en el entorno Python activo."""
    errores: list[str] = []
    for dist in sorted(md.distributions(), key=lambda d: (d.metadata["Name"] or "").lower()):
        nombre = dist.metadata["Name"] or "desconocido"
        lic_expr = dist.metadata.get("License-Expression") or ""
        lic_raw = dist.metadata.get("License") or ""
        classifiers = [c for c in dist.metadata.get_all("Classifier", []) if c.startswith("License ::")]
        error = evaluar_distribucion(nombre, lic_expr, lic_raw, classifiers)
        if error:
            errores.append(error)
    errores.extend(verificar_spdx_en_src())
    return errores


def main() -> int:
    errores = verificar_entorno()
    if errores:
        for err in errores:
            print(f"❌ {err}", file=sys.stderr)
        return 1
    print("✅ Licencias de dependencias y cabeceras SPDX compatibles con AGPL-3.0-or-later")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
