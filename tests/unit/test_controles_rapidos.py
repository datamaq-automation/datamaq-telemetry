"""tests/unit/test_controles_rapidos.py — Controles previos al push (decisión 2026-12-24_suite-completa-en-github)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts.tests_de_archivos import MAXIMO_POR_MODULO, elegir_tests

RAIZ = Path(__file__).resolve().parents[2]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    unit = tmp_path / "tests" / "unit"
    unit.mkdir(parents=True)
    (unit / "test_a.py").write_text("from src.domain.a import A\n")
    (unit / "test_b.py").write_text("from src.domain import a, b\n")
    (unit / "test_parecido.py").write_text("from src.domain.abc import X\n")
    for i in range(MAXIMO_POR_MODULO + 1):
        (unit / f"test_comun_{i}.py").write_text("import src.comun\n")
    return tmp_path


def test_elige_los_tests_tocados_y_los_que_importan_el_modulo(repo: Path) -> None:
    assert elegir_tests(["src/domain/a.py"], repo) == ["tests/unit/test_a.py", "tests/unit/test_b.py"]
    assert elegir_tests(["tests/unit/test_parecido.py", "docs/x.md"], repo) == ["tests/unit/test_parecido.py"]


def test_no_suma_un_modulo_muy_usado_ni_archivos_borrados(repo: Path) -> None:
    assert elegir_tests(["src/comun.py", "tests/unit/test_borrado.py", "tests/helpers/x.py", ""], repo) == []


@pytest.mark.parametrize("etapas", ["7", "0,,1", "todas", ""])
def test_gauntlet_rechaza_etapas_invalidas(etapas: str) -> None:
    res = subprocess.run(
        ["bash", "scripts/gauntlet.sh", f"--etapas={etapas}"], cwd=RAIZ, capture_output=True, text=True
    )
    assert res.returncode == 2
    assert "--etapas espera" in res.stdout


def test_gauntlet_corre_solo_la_etapa_pedida_sin_declararse_completo() -> None:
    res = subprocess.run(["bash", "scripts/gauntlet.sh", "--etapas=0"], cwd=RAIZ, capture_output=True, text=True)
    assert res.returncode == 0, res.stdout + res.stderr
    assert "[0/7]" in res.stdout
    assert "[1/7]" not in res.stdout
    assert "solo etapas 0" in res.stdout
