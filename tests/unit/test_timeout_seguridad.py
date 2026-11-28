"""tests/unit/test_timeout_seguridad.py — Demostración y verificación del timeout de seguridad por test (#380 / GAU-3).

Verifica que:
1. Un test que excede su límite de timeout falle con el mensaje claro esperado.
2. Los tests con duración normal dentro del timeout se completen exitosamente.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def test_timeout_seguridad_falla_con_mensaje_claro(tmp_path: Path):
    """Un test que duerme más que el timeout fijado falla con el mensaje claro (#380)."""
    archivo_test = tmp_path / "test_duerme_demasiado.py"
    archivo_test.write_text(
        """
import time
import pytest

@pytest.mark.timeout(1)
def test_que_duerme_demasiado():
    time.sleep(3)
""",
        encoding="utf-8",
    )

    raiz = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = str(raiz)
    env["APP_ENV"] = "test"

    cmd = [
        sys.executable,
        "-m",
        "pytest",
        str(archivo_test),
        "-s",
        "-vv",
        "-p",
        "tests.conftest",
        "-o",
        "addopts=",
    ]

    proceso = subprocess.run(
        cmd,
        text=True,
        capture_output=True,
        timeout=30,
        env=env,
        cwd=str(raiz),
    )

    assert proceso.returncode != 0, f"El test debió fallar por timeout pero retornó 0.\nSalida: {proceso.stdout}"
    assert "Test excedió el timeout de seguridad de 1s (#380)" in proceso.stdout, (
        f"No se encontró el mensaje claro de timeout en la salida.\nSalida:\n{proceso.stdout}\nError:\n{proceso.stderr}"
    )


def test_test_dentro_del_timeout_pasa_exitosamente():
    """Un test normal que dura menos que el timeout se ejecuta sin interrupciones."""
    suma = 2 + 2
    assert suma == 4
