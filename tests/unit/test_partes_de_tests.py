"""tests/unit/test_partes_de_tests.py — El CI reparte los tests sin perder ninguno y une su cobertura."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.partes_de_tests import descubrir, main, repartir

RAIZ = Path(__file__).resolve().parents[2]
DIRECTORIOS = ["tests/unit", "tests/domain", "tests/application", "tests/infrastructure"]


def test_ningun_archivo_se_pierde_ni_se_repite(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(RAIZ)
    repartidos: list[str] = []
    for parte in range(1, 5):
        assert main([f"{parte}/4", *DIRECTORIOS]) == 0
        salida = capsys.readouterr().out.splitlines()
        assert salida
        repartidos += salida
    assert sorted(repartidos) == descubrir(DIRECTORIOS)


def test_reparte_por_duracion_y_acepta_archivos_sin_medir() -> None:
    partes = repartir(["a", "b", "c", "nuevo"], 2, {"a": 10, "b": 6, "c": 5})
    assert partes == [["a", "nuevo"], ["b", "c"]]


def test_parte_fuera_de_rango() -> None:
    assert main(["5/4", "tests/unit"]) == 2


@pytest.mark.parametrize("argumento", ["--parte=0/4", "--parte=2", "--unir-cobertura=", "--unir-cobertura=x"])
def test_gauntlet_rechaza_partes_invalidas(argumento: str) -> None:
    res = subprocess.run(["bash", "scripts/gauntlet.sh", argumento], cwd=RAIZ, capture_output=True, text=True)
    assert res.returncode == 2, res.stdout


def _unir(tmp_path: Path, partes: dict[int, set[int]], total: int = 2) -> subprocess.CompletedProcess[str]:
    """Une coberturas sintéticas de un módulo de 20 líneas en una copia mínima del repo."""
    from coverage import CoverageData

    for carpeta in ("scripts", "src/domain", "reports"):
        (tmp_path / carpeta).mkdir(parents=True)
    for archivo in ("scripts/gauntlet.sh", "scripts/verificar_cobertura_umbrales.py", "pyproject.toml"):
        (tmp_path / archivo).write_text((RAIZ / archivo).read_text(encoding="utf-8"), encoding="utf-8")
    modulo = tmp_path / "src" / "domain" / "m.py"
    modulo.write_text("".join(f"x{i} = {i}\n" for i in range(1, 21)))
    for parte, lineas in partes.items():
        datos = CoverageData(basename=str(tmp_path / "reports" / f"cobertura.{parte}"))
        datos.add_arcs({str(modulo): {(n, n + 1) for n in lineas}})
        datos.write()
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    entorno = {**{k: v for k, v in os.environ.items() if not k.startswith("COV")}, "CI": "true"}
    entorno["PATH"] = f"{Path(sys.executable).parent}:{entorno['PATH']}"
    return subprocess.run(
        ["bash", "scripts/gauntlet.sh", f"--unir-cobertura={total}"],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
    )


def test_la_union_alcanza_el_umbral_que_cada_parte_sola_no(tmp_path: Path) -> None:
    res = _unir(tmp_path, {1: set(range(1, 10)), 2: set(range(10, 19))})
    assert res.returncode == 0, res.stdout + res.stderr
    assert "95.00%" in res.stdout


def test_la_union_falla_bajo_el_umbral(tmp_path: Path) -> None:
    assert _unir(tmp_path, {1: set(range(1, 10)), 2: set(range(10, 13))}).returncode == 14


def test_la_union_falla_si_falta_una_parte(tmp_path: Path) -> None:
    res = _unir(tmp_path, {1: set(range(1, 19))})
    assert res.returncode == 14
    assert "falta la cobertura de la parte 2 de 2" in res.stdout
