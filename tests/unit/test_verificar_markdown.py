"""tests/unit/test_verificar_markdown.py — Enlaces rotos y specs sin estado en la documentación."""

import subprocess
from pathlib import Path

import pytest

from scripts.verificar_markdown import RAIZ, archivos_versionados, error_de_estado, leer_texto, verificar


def _repo(tmp_path: Path, archivos: dict[str, str]) -> list[str]:
    for nombre, texto in archivos.items():
        ruta = tmp_path / nombre
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto, encoding="utf-8")
    return verificar(tmp_path, list(archivos))


def test_el_repo_no_tiene_enlaces_rotos_ni_specs_sin_estado():
    assert verificar(RAIZ, archivos_versionados(RAIZ)) == []


@pytest.mark.parametrize(
    "enlace",
    [
        "b.md",
        "./b.md#parte",
        "../README.md",
        "/docs/b.md",
        "con%20espacio.md",
        "#titulo",
        "https://x.ar/a.md",
        "mailto:a@x.ar",
    ],
)
def test_acepta_enlaces_que_existen_o_que_salen_del_repo(tmp_path, enlace):
    archivos = {"docs/a.md": f"[x]({enlace})", "docs/b.md": "", "docs/con espacio.md": "", "README.md": ""}
    assert _repo(tmp_path, archivos) == []


@pytest.mark.parametrize(
    ("enlace", "motivo"),
    [
        ("no-existe.md", "enlace roto"),
        ("no-existe.md 'título'", "enlace roto"),
        ("../../afuera.md", "enlace fuera del repo"),
        ("file:///home/alguien/a.md", "ruta de una computadora"),
    ],
)
def test_rechaza_enlaces_rotos_y_dice_la_linea(tmp_path, enlace, motivo):
    errores = _repo(tmp_path, {"docs/a.md": f"uno\n[x]({enlace})"})
    assert len(errores) == 1
    assert errores[0].startswith("docs/a.md:2: ")
    assert motivo in errores[0]


def test_revisa_imagenes_y_dos_enlaces_en_la_misma_linea(tmp_path):
    assert len(_repo(tmp_path, {"docs/a.md": "![i](no.png) y [x](tampoco.md)"})) == 2


def test_no_revisa_enlaces_de_ejemplo_dentro_de_un_bloque_de_codigo(tmp_path):
    texto = "```md\n[x](no-existe.md)\n```\n[y](tampoco.md)"
    errores = _repo(tmp_path, {"docs/a.md": texto})
    assert errores == ["docs/a.md:4: enlace roto: tampoco.md"]


@pytest.mark.parametrize("archivo", ["src/x.py", ".github/workflows/ci.yml", "scripts/x.sh", "AGENTS.md"])
def test_rechaza_menciones_a_documentos_que_no_existen(tmp_path, archivo):
    assert _repo(tmp_path, {archivo: "# ver docs/borrado.md §2"}) == [f"{archivo}:1: no existe docs/borrado.md"]


@pytest.mark.parametrize("mencion", ["app-datamaq/docs/borrado.md", "decisions/2026-01-01_algo.md", "../specs/otra.md"])
def test_acepta_menciones_a_otros_repos(tmp_path, mencion):
    assert _repo(tmp_path, {"src/x.py": f"# ver {mencion}"}) == []


@pytest.mark.parametrize("estado", ["en construcción", "Aprobada, sin empezar", "en duda. Falta decidir"])
def test_acepta_los_estados_de_una_spec(estado):
    assert error_de_estado("specs/a.md", f"# A\n\n> **Estado:** {estado}\n") is None


@pytest.mark.parametrize(
    ("texto", "motivo"),
    [
        ("# A\n\nSin nada", "falta la línea"),
        ("# A\n" + "\n" * 20 + "> **Estado:** en duda", "falta la línea"),
        ("# A\n> **Estado:** implementada", "estado no válido"),
        ("# A\n> **Estado:**", "estado no válido"),
    ],
)
def test_rechaza_specs_sin_estado_valido(tmp_path, texto, motivo):
    errores = _repo(tmp_path, {"specs/a.md": texto})
    assert len(errores) == 1
    assert motivo in errores[0]


def test_el_estado_se_pide_solo_en_specs(tmp_path):
    assert _repo(tmp_path, {"docs/a.md": "# A", "specs/openapi.json": "{}"}) == []


def test_saltea_binarios_y_archivos_que_no_estan(tmp_path):
    (tmp_path / "x.png").write_bytes(b"\0docs/borrado.md")
    assert leer_texto(tmp_path / "x.png") is None
    assert verificar(tmp_path, ["x.png", "no-esta.md"]) == []


def test_el_gauntlet_lo_corre_en_los_dos_modos():
    gauntlet = (RAIZ / "scripts" / "gauntlet.sh").read_text(encoding="utf-8")
    assert gauntlet.count("python3 scripts/verificar_markdown.py") == 2


def test_como_comando_termina_en_cero():
    corrida = subprocess.run(["python3", "scripts/verificar_markdown.py"], cwd=RAIZ, capture_output=True, text=True)
    assert corrida.returncode == 0, corrida.stdout
