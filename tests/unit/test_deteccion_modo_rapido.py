"""tests/unit/test_deteccion_modo_rapido.py

Pruebas unitarias para la detección unificada de cambios en documentación
vs código que requiere Gauntlet completo (GAU-2, #379).
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from scripts.es_solo_documentacion import es_archivo_salteable, es_solo_documentacion


@pytest.mark.parametrize(
    ("ruta", "esperado_salteable"),
    [
        ("docs/x.md", True),
        ("docs/arquitectura/clean.md", True),
        ("specs/ingesta.md", True),
        ("specs/done/modulo.md", True),
        ("README.md", True),
        ("TODO.md", True),
        ("guia.md", True),
        # Archivos que DEBEN disparar el Gauntlet completo (#379)
        ("tests/fixtures/x.json", False),
        ("tests/fixtures/ti/trafo2_369_quiebre_2026-10-06.csv", False),
        ("pyrightconfig.json", False),
        (".githooks/pre-push", False),
        ("alembic.ini", False),
        ("alembic/script.py.mako", False),
        ("deploy/systemd/telemetry.service", False),
        ("deploy/mosquitto/mosquitto.conf", False),
        (".env.example", False),
        ("schema.sql", False),
        ("src/main.py", False),
        ("scripts/pre-push.sh", False),
        ("requirements.txt", False),
        ("requirements.lock", False),
        (".github/workflows/ci.yml", False),
    ],
)
def test_es_archivo_salteable(ruta: str, esperado_salteable: bool) -> None:
    assert es_archivo_salteable(ruta) is esperado_salteable


def test_es_solo_documentacion_lista_vacia() -> None:
    assert es_solo_documentacion([]) is False
    assert es_solo_documentacion(["   ", ""]) is False


def test_es_solo_documentacion_conjuntos_validos() -> None:
    assert es_solo_documentacion(["docs/x.md", "README.md", "specs/done/feat.md"]) is True


def test_es_solo_documentacion_conjuntos_mixtos_fallan() -> None:
    assert es_solo_documentacion(["docs/x.md", "tests/fixtures/x.json"]) is False
    assert es_solo_documentacion(["README.md", "pyrightconfig.json"]) is False
    assert es_solo_documentacion(["docs/x.md", ".githooks/pre-push"]) is False


def test_cli_es_solo_documentacion_exit_codes() -> None:
    # Caso documentación -> exit 0
    res_ok = subprocess.run(
        [sys.executable, "scripts/es_solo_documentacion.py", "docs/x.md", "README.md"],
        capture_output=True,
        check=False,
    )
    assert res_ok.returncode == 0

    # Caso mixto / código -> exit 1
    res_fail = subprocess.run(
        [sys.executable, "scripts/es_solo_documentacion.py", "docs/x.md", "alembic.ini"],
        capture_output=True,
        check=False,
    )
    assert res_fail.returncode == 1

    # Caso por stdin
    proc = subprocess.Popen(
        [sys.executable, "scripts/es_solo_documentacion.py"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    _, _ = proc.communicate(input="docs/x.md\ntests/fixtures/x.json\n")
    assert proc.returncode == 1
