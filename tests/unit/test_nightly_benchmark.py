"""tests/unit/test_nightly_benchmark.py — El benchmark de latencia corre en el nightly sin bloquear (#459)."""

import os
import subprocess
import sys
from pathlib import Path

import yaml

RAIZ = Path(__file__).resolve().parents[2]


def _job() -> dict:
    flujo = yaml.safe_load((RAIZ / ".github/workflows/ci-nightly.yml").read_text(encoding="utf-8"))
    return flujo["jobs"]["benchmark-latencia"]


def test_el_nightly_corre_el_benchmark_sin_bloquear():
    job = _job()
    assert job["continue-on-error"] is True
    assert job["runs-on"] == ["self-hosted", "linux", "datamaq-ci"]
    assert job["timeout-minutes"] <= 10
    # Después del gauntlet, para medir con el runner libre, y también si aquel falló.
    assert (job["needs"], job["if"]) == ("test-fresh-deps", "always()")
    comandos = " ".join(paso.get("run", "") for paso in job["steps"])
    assert "pytest tests/benchmarks" in comandos


def test_el_benchmark_sigue_fuera_del_gate():
    for ruta in (".github/workflows/ci.yml", "scripts/gauntlet.sh"):
        assert "tests/benchmarks" not in (RAIZ / ruta).read_text(encoding="utf-8")


def test_el_benchmark_registra_la_mediana_en_el_resumen(tmp_path: Path):
    resumen = tmp_path / "resumen.md"

    subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "tests/benchmarks",
            "-q",
            "-p",
            "no:randomly",
            "-p",
            "no:cacheprovider",
            "--no-cov",
        ],
        cwd=RAIZ,
        env={**os.environ, "APP_ENV": "test", "GITHUB_STEP_SUMMARY": str(resumen)},
        capture_output=True,
        check=False,  # El umbral depende de la carga: acá solo importa que la medida quede registrada.
    )

    assert "mediana" in resumen.read_text(encoding="utf-8")
