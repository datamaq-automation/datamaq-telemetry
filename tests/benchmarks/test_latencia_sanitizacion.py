# tests/benchmarks/test_latencia_sanitizacion.py
"""Benchmark del criterio de latencia del filtro de sanitización de logs (Issue #348).

NO corre en el gauntlet de push ni en CI (tests/benchmarks no está en el gauntlet). La decisión es
`decisions/2026-11-29_latencia-fuera-del-gate-de-push.md` del repo padre: la latencia depende de la carga
de la máquina (en reposo 0,017 ms; con carga de CI 0,12 ms), así que no puede bloquear un merge.

Se corre a mano o en el nightly, en una máquina en reposo:
    APP_ENV=test .venv/bin/pytest tests/benchmarks -q -p no:randomly --no-cov
"""

import logging
import os
import statistics
import time

from src.infrastructure.security.logging_filter import SanitizingLoggingFilter


def test_rendimiento_filtro_menor_a_0_1_ms_por_registro():
    """Criterio del Issue #348: el filtro agrega menos de 0,1 ms por registro.

    Se mide la mediana de 5 rondas de 500 iteraciones, no una sola medición ni el mínimo: una medición única
    depende del ruido del planificador, y el mínimo ocultaría regresiones. El umbral no cambia.
    """
    filtro = SanitizingLoggingFilter()
    record = logging.LogRecord(
        name="bench",
        level=logging.INFO,
        pathname="src/main.py",
        lineno=10,
        msg="Operacion normal usuario=test password=password123 token=abcde_12345",
        args=(),
        exc_info=None,
    )

    promedios_ms = []
    for _ in range(5):
        t0 = time.perf_counter()
        for _ in range(500):
            filtro.filter(record)
        promedios_ms.append(((time.perf_counter() - t0) / 500) * 1000)

    mediana_ms = statistics.median(promedios_ms)
    # Queda registrada también cuando pasa, para seguir la tendencia (#459).
    linea = f"Latencia del filtro de sanitización: mediana {mediana_ms:.4f} ms (límite 0.1 ms)"
    print(linea)
    if resumen := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(resumen, "a", encoding="utf-8") as f:
            f.write(linea + "\n")
    assert mediana_ms < 0.1, f"Latencia excedida: mediana {mediana_ms:.4f} ms (rondas: {promedios_ms})"
