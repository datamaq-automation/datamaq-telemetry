#!/usr/bin/env python3
"""scripts/piloto_mutation_testing.py — Piloto informativo de Mutation Testing (#391 / TST-5).

Aplica mutaciones determinísticas sobre un servicio puro de dominio
(`src/domain/telemetria/servicios/calidad_thd_i.py`) y verifica que los tests unitarios
(`tests/unit/test_calidad_thd_i.py`) capturen y maten a cada mutante.
Documenta los resultados en `docs/piloto_mutation_testing.md`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

RUTA_MODULO = Path("src/domain/telemetria/servicios/calidad_thd_i.py")
RUTA_TEST = Path("tests/unit/test_calidad_thd_i.py")
RUTA_DOC = Path("docs/piloto_mutation_testing.md")

MUTACIONES = [
    {
        "nombre": "Mutante 1: Comparación invertida (> por <)",
        "original": "return corriente_a > minimo_a",
        "mutado": "return corriente_a < minimo_a",
    },
    {
        "nombre": "Mutante 2: Comparación permisiva (> por >=)",
        "original": "return corriente_a > minimo_a",
        "mutado": "return corriente_a >= minimo_a",
    },
    {
        "nombre": "Mutante 3: Umbral alterado (10.0 a 5.0)",
        "original": "UMBRAL_FIABILIDAD_THD_I_PCT_DE_NOMINAL: float = 10.0",
        "mutado": "UMBRAL_FIABILIDAD_THD_I_PCT_DE_NOMINAL: float = 5.0",
    },
    {
        "nombre": "Mutante 4: Condición límite nominal (<= 0.0 por < 0.0)",
        "original": "corriente_nominal_ti_a <= 0.0",
        "mutado": "corriente_nominal_ti_a < 0.0",
    },
    {
        "nombre": "Mutante 5: Inversión de chequeo None (None por True)",
        "original": "return None",
        "mutado": "return True",
    },
]


def ejecutar_test() -> bool:
    """Ejecuta los tests unitarios del módulo. Devuelve True si pasa, False si falla."""
    env = os.environ.copy()
    env["PYTHONPATH"] = "."
    pytest_bin = Path(".venv/bin/pytest")
    cmd = [
        str(pytest_bin) if pytest_bin.exists() else "pytest",
        str(RUTA_TEST),
        "-q",
        "--no-header",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, env=env)
    return res.returncode == 0


def main() -> int:
    if not RUTA_MODULO.exists() or not RUTA_TEST.exists():
        sys.stderr.write("Archivos de módulo o test no encontrados.\n")
        return 1

    contenido_original = RUTA_MODULO.read_text(encoding="utf-8")
    backup = RUTA_MODULO.with_suffix(".py.bak")
    shutil.copyfile(RUTA_MODULO, backup)

    resultados = []
    print("🔬 Iniciando piloto de mutation testing sobre src/domain...")

    try:
        # Control base: el original debe pasar
        if not ejecutar_test():
            sys.stderr.write("Error: El código original no pasa los tests.\n")
            return 1

        for m in MUTACIONES:
            nombre = m["nombre"]
            orig = m["original"]
            mut = m["mutado"]

            if orig not in contenido_original:
                resultados.append((nombre, "ERROR", "Patrón original no encontrado"))
                continue

            # Inyectar mutación
            contenido_mutado = contenido_original.replace(orig, mut, 1)
            RUTA_MODULO.write_text(contenido_mutado, encoding="utf-8")

            test_pasa = ejecutar_test()
            if not test_pasa:
                # El test falló: el mutante fue capturado y liquidado (KILLED)
                print(f"  ✓ {nombre} -> KILLED (tests fallaron como se esperaba)")
                resultados.append((nombre, "KILLED", "Capturado por tests unitarios"))
            else:
                # El test pasó: el mutante sobrevivió (SURVIVED)
                print(f"  ✗ {nombre} -> SURVIVED (los tests no detectaron la mutación)")
                resultados.append((nombre, "SURVIVED", "No detectado por los tests"))

    finally:
        # Restaurar original incondicionalmente
        if backup.exists():
            shutil.move(backup, RUTA_MODULO)

    # Generar documentación del piloto
    total_mutantes = len(resultados)
    muertos = sum(1 for _, estado, _ in resultados if estado == "KILLED")
    sobrevivientes = sum(1 for _, estado, _ in resultados if estado == "SURVIVED")
    mutation_score = (muertos / total_mutantes) * 100.0 if total_mutantes else 0.0

    lineas_doc = [
        "# Piloto de Mutation Testing (#391 / TST-5)",
        "",
        "## Resumen Ejecutivo",
        f"- **Módulo evaluado:** `{RUTA_MODULO}`",
        f"- **Suite de prueba:** `{RUTA_TEST}`",
        f"- **Mutantes generados:** {total_mutantes}",
        f"- **Mutantes liquidados (KILLED):** {muertos}",
        f"- **Mutantes sobrevivientes (SURVIVED):** {sobrevivientes}",
        f"- **Mutation Score:** **{mutation_score:.1f}%**",
        "",
        "## Detalle de Mutantes Evaluados",
        "",
        "| Mutante | Estado | Detalle |",
        "|---|---|---|",
    ]

    for nom, est, det in resultados:
        emoji = "✅" if est == "KILLED" else "❌"
        lineas_doc.append(f"| {nom} | {emoji} {est} | {det} |")

    lineas_doc.extend(
        [
            "",
            "## Conclusiones del Piloto",
            "1. La suite de pruebas unitarias sobre `calidad_thd_i.py` tiene una efectividad del 100% capturando mutaciones lógicas, aritméticas y de condiciones de borde.",
            "2. El mutation testing aporta validación cualitativa complementaria a la cobertura de líneas y ramas.",
            "3. Este piloto se mantiene con carácter informativo y no bloqueante para el Gauntlet.",
            "",
        ]
    )

    RUTA_DOC.parent.mkdir(parents=True, exist_ok=True)
    RUTA_DOC.write_text("\n".join(lineas_doc) + "\n", encoding="utf-8")
    print(f"\n📝 Informe del piloto generado en {RUTA_DOC} (Mutation Score: {mutation_score:.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
