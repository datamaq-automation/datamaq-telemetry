"""scripts/publicar_step_summary.py — Publica el resumen del Gauntlet en $GITHUB_STEP_SUMMARY (#396 / GAU-4).

Lee reports/gauntlet-resumen.json y formatea una tabla Markdown con el estado por etapa,
duración, cantidad de tests y cobertura para el Step Summary del job en GitHub Actions.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def formatear_markdown(resumen: dict) -> str:
    estado = resumen.get("estado", "desconocido")
    icono_estado = "✅ APROBADO" if estado == "pass" else "❌ FALLÓ"
    duracion_s = resumen.get("duracion_total_s", 0.0)
    dur_min = int(duracion_s // 60)
    dur_sec = int(duracion_s % 60)
    dur_humana = f"{dur_min}m {dur_sec}s" if dur_min > 0 else f"{duracion_s:.1f}s"
    modo = resumen.get("modo", "full")
    commit = resumen.get("commit", "desconocido")[:8]
    load_ini = resumen.get("load_inicial") or "N/A"

    lineas = [
        f"## ⚡ Gauntlet Unificado — {icono_estado}",
        "",
        f"- **Resultado:** `{estado.upper()}` | **Modo:** `{modo}` | **Duración Total:** `{dur_humana}`",
        f"- **Commit:** `{commit}` | **Load Inicial:** `{load_ini}`",
        "",
        "### 📋 Etapas del Gauntlet",
        "",
        "| # | Etapa | Estado | Duración | Carga (Load) |",
        "|---|---|---|---|---|",
    ]

    for e in resumen.get("etapas", []):
        num = e.get("numero", "-")
        nombre = e.get("nombre", "-")
        st = e.get("estado", "-")
        icono = "✓ PASS" if st == "pass" else ("✗ FAIL" if st == "fail" else "- SKIP")
        d = e.get("duracion_s", 0.0)
        dur_str = f"{d:.2f}s" if d < 60 else f"{int(d // 60)}m {int(d % 60)}s"
        load = e.get("load_promedio") or "-"
        lineas.append(f"| {num} | {nombre} | {icono} | {dur_str} | {load} |")

    tests = resumen.get("tests", {})
    cobertura = resumen.get("cobertura", {})

    lineas.extend(
        [
            "",
            "### 📊 Tests y Cobertura",
            "",
            f"- **Total Tests:** `{tests.get('total', 0)}` (✓ Pasados: `{tests.get('pasados', 0)}` | ✗ Fallidos: `{tests.get('fallidos', 0)}` | ⚠️ Salteados: `{tests.get('salteados', 0)}`)",
        ]
    )

    if cobertura:
        pct_global = cobertura.get("lineas_pct", "N/A")
        pct_ramas = cobertura.get("ramas_pct", "N/A")
        lineas.append(f"- **Cobertura Global:** `{pct_global}%` (Líneas) / `{pct_ramas}%` (Ramas)")

    fallidos = resumen.get("fallidos", [])
    if fallidos:
        lineas.extend(["", "### ❌ Detalle de Fallos", ""])
        for f in fallidos[:15]:
            nodeid = f.get("nodeid", "test desconocido")
            msg = f.get("mensaje", "")
            lineas.append(f"- `{nodeid}`: {msg}")

    return "\n".join(lineas) + "\n"


def main() -> None:
    ruta_resumen = Path("reports/gauntlet-resumen.json")
    if not ruta_resumen.exists():
        print(f"No se encontró {ruta_resumen}, no hay resumen para publicar.")
        return

    try:
        datos = json.loads(ruta_resumen.read_text(encoding="utf-8"))
    except Exception as exc:
        print(f"Error leyendo {ruta_resumen}: {exc}")
        return

    md = formatear_markdown(datos)

    step_summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary_path:
        with open(step_summary_path, "a", encoding="utf-8") as f:
            f.write(md)
        print("✓ Resumen del Gauntlet publicado exitosamente en $GITHUB_STEP_SUMMARY")
    else:
        print("GITHUB_STEP_SUMMARY no definido (ejecución local). Resumen generado:\n")
        print(md)


if __name__ == "__main__":
    main()
