#!/usr/bin/env python3
"""scripts/verificar_cobertura_umbrales.py — Verificación de umbrales de cobertura (#391 / TST-5).

Valida:
1. Que la cobertura global con ramas alcance o supere el umbral configurado (>= 90%).
2. Que la cobertura específica de `src/domain` alcance o supere su umbral propio (>= 90%).
3. Que los umbrales configurados en pyproject.toml no desciendan respecto de la línea base histórica.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import tomllib

LINEA_BASE_GLOBAL_HISTORICA: float = 88.0
LINEA_BASE_DOMAIN_HISTORICA: float = 88.0


def cargar_umbrales_pyproject(ruta_pyproject: Path) -> tuple[float, float, bool]:
    """Carga los umbrales configurados y el flag branch desde pyproject.toml."""
    if not ruta_pyproject.exists():
        raise FileNotFoundError(f"No existe {ruta_pyproject}")

    datos = tomllib.loads(ruta_pyproject.read_text(encoding="utf-8"))
    tool_cov = datos.get("tool", {}).get("coverage", {})

    branch_activo = bool(tool_cov.get("run", {}).get("branch", False))
    umbral_global = float(tool_cov.get("report", {}).get("fail_under", 0.0))
    umbral_domain = float(tool_cov.get("domain", {}).get("fail_under", 0.0))

    return umbral_global, umbral_domain, branch_activo


def parsear_reporte_cobertura(ruta_reporte: Path) -> tuple[float, float]:
    """Calcula el porcentaje de cobertura global y de src/domain desde el reporte txt."""
    if not ruta_reporte.exists():
        raise FileNotFoundError(f"No existe el archivo de reporte {ruta_reporte}")

    contenido = ruta_reporte.read_text(encoding="utf-8", errors="replace")

    # Extraer total global
    # Formato 1: Required test coverage of X% reached. Total coverage: 91.76%
    cov_global = 0.0
    m_global = re.search(r"Total coverage:\s*([\d.]+)%", contenido)
    if m_global:
        cov_global = float(m_global.group(1))
    else:
        # Formato 2: TOTAL con ramas: TOTAL  23076   1668   5274    669    91%
        m_total_branch = re.search(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)%", contenido, re.MULTILINE)
        if m_total_branch:
            s_tot = int(m_total_branch.group(1))
            m_tot = int(m_total_branch.group(2))
            b_tot = int(m_total_branch.group(3))
            bp_tot = int(m_total_branch.group(4))
            tot_elem = s_tot + b_tot
            if tot_elem > 0:
                cov_global = round(((s_tot - m_tot + b_tot - bp_tot) / tot_elem) * 100.0, 2)
            else:
                cov_global = float(m_total_branch.group(5))
        else:
            # Formato 3: TOTAL sin ramas: TOTAL  23076   1668    93%
            m_total_simple = re.search(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)%", contenido, re.MULTILINE)
            if m_total_simple:
                cov_global = float(m_total_simple.group(3))

    # Calcular para src/domain sumando Stmts, Miss, Branch, BrPart
    stmts_domain = 0
    miss_domain = 0
    branches_domain = 0
    brpart_domain = 0

    for linea in contenido.splitlines():
        linea_str = linea.strip()
        if linea_str.startswith("src/domain/"):
            partes = re.split(r"\s+", linea_str)
            if len(partes) >= 6:
                try:
                    s = int(partes[1])
                    m = int(partes[2])
                    b = int(partes[3])
                    bp = int(partes[4])
                    stmts_domain += s
                    miss_domain += m
                    branches_domain += b
                    brpart_domain += bp
                except ValueError:
                    continue

    total_elementos = stmts_domain + branches_domain
    if total_elementos > 0:
        elementos_cubiertos = (stmts_domain - miss_domain) + (branches_domain - brpart_domain)
        cov_domain = round((elementos_cubiertos / total_elementos) * 100.0, 2)
    else:
        cov_domain = 0.0

    return cov_global, cov_domain


def main() -> int:
    parser = argparse.ArgumentParser(description="Verificar umbrales de cobertura")
    parser.add_argument("--cov-file", type=Path, default=Path(".coverage_report.txt"))
    parser.add_argument("--pyproject", type=Path, default=Path("pyproject.toml"))
    args = parser.parse_args()

    errores: list[str] = []

    # 1. Validar configuración en pyproject.toml
    try:
        umbral_global, umbral_domain, branch_activo = cargar_umbrales_pyproject(args.pyproject)
    except Exception as exc:
        sys.stderr.write(f"Error leyendo {args.pyproject}: {exc}\n")
        return 1

    if not branch_activo:
        errores.append("[FAIL] [tool.coverage.run] branch = true debe estar activado.")

    if umbral_global < LINEA_BASE_GLOBAL_HISTORICA:
        errores.append(
            f"[FAIL] Umbral global ({umbral_global}%) no puede ser inferior a la línea base histórica "
            f"({LINEA_BASE_GLOBAL_HISTORICA}%). El umbral solo sube."
        )

    if umbral_domain < LINEA_BASE_DOMAIN_HISTORICA:
        errores.append(
            f"[FAIL] Umbral de src/domain ({umbral_domain}%) no puede ser inferior a la línea base histórica "
            f"({LINEA_BASE_DOMAIN_HISTORICA}%). El umbral solo sube."
        )

    # 2. Validar ejecución contra reporte
    if not args.cov_file.exists():
        errores.append(f"[FAIL] No se encontró el reporte de cobertura en {args.cov_file}")
    else:
        cov_global, cov_domain = parsear_reporte_cobertura(args.cov_file)

        print(f"📊 Cobertura Global (con ramas): {cov_global:.2f}% (requerido >= {umbral_global}%)")
        print(f"🏛️ Cobertura src/domain (con ramas): {cov_domain:.2f}% (requerido >= {umbral_domain}%)")

        if cov_global < umbral_global:
            errores.append(f"[FAIL] Cobertura global ({cov_global:.2f}%) por debajo del umbral ({umbral_global}%).")

        if cov_domain < umbral_domain:
            errores.append(f"[FAIL] Cobertura src/domain ({cov_domain:.2f}%) por debajo del umbral ({umbral_domain}%).")

    if errores:
        for err in errores:
            sys.stderr.write(f"{err}\n")
        return 1

    print("✓ Todos los umbrales de cobertura (global y src/domain) fueron respetados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
