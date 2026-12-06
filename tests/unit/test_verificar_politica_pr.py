# tests/unit/test_verificar_politica_pr.py
"""Política de PR del CI (CI-8, #213): formato, capas, tamaño y sus exclusiones."""

import subprocess
from datetime import datetime, timezone

import pytest

from scripts.verificar_politica_pr import (
    VARIABLES_GIT_DE_HOOK,
    Commit,
    _entorno_sin_git_de_hook,
    es_excluido_del_tamano,
    evaluar,
    leer_commits,
    leer_numstat,
)

AHORA = datetime(2026, 11, 29, tzinfo=timezone.utc)
HASH = "a" * 40


def _commit(asunto: str, archivos=("src/x.py",), padres: int = 1, hash_: str = HASH) -> Commit:
    return Commit(hash_, asunto, padres, tuple(archivos))


def _evaluar(commits=None, numstat=None, cuerpo=""):
    return evaluar(
        commits or [_commit("feat(sge): algo")],
        numstat if numstat is not None else [(10, 2, "src/x.py")],
        cuerpo,
        "b" * 40,
        AHORA,
        AHORA,
        0.5,
    )


def _nombres_fallidos(informe) -> set[str]:
    return {f["nombre"] for f in informe["fallidos"]}


# ---- 1. Formato Conventional Commits ----


@pytest.mark.parametrize(
    "asunto",
    [
        "feat(sge): normalización de EnPIs",
        "fix(ci): corregir el runner",
        "chore(deps): separar locks",
        "test(matriz-roles): fixture de módulo",
        "feat: sin scope",
        "fix(facturas)!: cambio rompiente",
    ],
)
def test_formato_acepta_conventional_commits(asunto):
    assert "formato_conventional_commits" not in _nombres_fallidos(_evaluar([_commit(asunto)]))


@pytest.mark.parametrize("asunto", ["Arreglo rápido", "wip", "feat sin dos puntos", "feat(): vacío", "merge: x"])
def test_formato_rechaza_commit_fuera_de_formato_e_informa_hash_y_mensaje(asunto):
    informe = _evaluar([_commit(asunto, hash_="c" * 40)])

    fallo = next(f for f in informe["fallidos"] if f["nombre"] == "formato_conventional_commits")
    assert fallo["hash"] == "c" * 40
    assert fallo["mensaje"] == asunto
    assert informe["codigo_salida"] == 1


def test_merge_se_omite_de_formato_con_aviso():
    informe = _evaluar([_commit("Merge branch 'develop'", padres=2)])

    assert "formato_conventional_commits" not in _nombres_fallidos(informe)
    assert any("merge" in a for a in informe["avisos"])


# ---- 2. Sin mezclar capas ----


def test_commit_que_mezcla_src_con_scripts_falla_e_informa_archivos_de_cada_lado():
    informe = _evaluar([_commit("feat(x): mezcla", archivos=("src/a.py", "scripts/b.py"))])

    fallo = next(f for f in informe["fallidos"] if f["nombre"] == "sin_mezclar_capas")
    assert fallo["archivos_src"] == ["src/a.py"]
    assert fallo["archivos_tooling"] == ["scripts/b.py"]


@pytest.mark.parametrize("archivo", [".github/workflows/ci.yml", ".githooks/pre-push", "scripts/gauntlet.sh"])
def test_mezcla_detecta_cada_prefijo_de_tooling(archivo):
    informe = _evaluar([_commit("feat(x): mezcla", archivos=("src/a.py", archivo))])

    assert "sin_mezclar_capas" in _nombres_fallidos(informe)


def test_commits_separados_por_capa_pasan():
    commits = [
        _commit("chore(ci): verificar PR", archivos=("scripts/v.py", ".github/workflows/ci.yml"), hash_="1" * 40),
        _commit("feat(x): producto", archivos=("src/a.py", "tests/unit/test_a.py"), hash_="2" * 40),
    ]

    assert "sin_mezclar_capas" not in _nombres_fallidos(_evaluar(commits))


def test_commit_que_mezcla_capas_con_justificacion_pasa_y_la_informa():
    cuerpo = "Release develop -> main.\n\nCapas justificadas: commits históricos ya aprobados (#518, #554)\n"
    informe = _evaluar([_commit("feat(x): mezcla", archivos=("src/a.py", "scripts/b.py"))], cuerpo=cuerpo)

    assert "sin_mezclar_capas" not in _nombres_fallidos(informe)
    assert any("commits históricos ya aprobados (#518, #554)" in a for a in informe["avisos"])


def test_justificacion_capas_vacia_no_cuenta():
    informe = _evaluar(
        [_commit("feat(x): mezcla", archivos=("src/a.py", "scripts/b.py"))],
        cuerpo="Capas justificadas:   \n",
    )

    assert "sin_mezclar_capas" in _nombres_fallidos(informe)


# ---- 3. Tamaño y excepción ----


def test_pr_de_mas_de_500_lineas_sin_justificacion_falla():
    informe = _evaluar(numstat=[(400, 150, "src/x.py")])

    assert "tamano_pr" in _nombres_fallidos(informe)
    assert informe["tamano"]["lineas"] == 550


def test_pr_de_mas_de_500_lineas_con_justificacion_pasa_y_la_informa():
    cuerpo = "Resumen del PR.\n\nTamaño justificado: migración de datos de la tanda 2\n"

    informe = _evaluar(numstat=[(400, 150, "src/x.py")], cuerpo=cuerpo)

    assert "tamano_pr" not in _nombres_fallidos(informe)
    assert any("migración de datos de la tanda 2" in a for a in informe["avisos"])


def test_justificacion_vacia_no_cuenta():
    informe = _evaluar(numstat=[(400, 150, "src/x.py")], cuerpo="Tamaño justificado:   \n")

    assert "tamano_pr" in _nombres_fallidos(informe)


def test_lock_de_2000_lineas_con_100_de_codigo_pasa():
    # Criterio bloqueante del Issue #213: las exclusiones están testeadas.
    numstat = [(2000, 0, "requirements.lock"), (100, 0, "src/x.py")]

    informe = _evaluar(numstat=numstat)

    assert "tamano_pr" not in _nombres_fallidos(informe)
    assert informe["tamano"]["lineas"] == 100
    assert informe["tamano"]["excluidas"] == 2000


@pytest.mark.parametrize(
    "ruta, excluida",
    [
        ("requirements.lock", True),
        ("requirements-dev.lock", True),
        ("requirements.txt", False),
        ("alembic/versions/abc_autogen.py", True),
        ("tests/fixtures/medidor.json", True),
        ("specs/openapi.json", True),
        ("specs/diseno_baseline.json", True),
        ("docs/guia.md", True),
        ("docs/sub/guia.md", False),
        ("src/alembic/versions/x.py", False),
        ("tests/unit/test_x.py", False),
        ("src/infrastructure/fastapi/routes/x.py", False),
    ],
)
def test_exclusiones_del_tamano(ruta, excluida):
    assert es_excluido_del_tamano(ruta) is excluida


def test_binarios_no_suman_al_tamano():
    # `git diff --numstat` muestra "-" para binarios; leer_numstat los descarta.
    assert "tamano_pr" not in _nombres_fallidos(_evaluar(numstat=[(0, 0, "img.png")]))


# ---- Salida (subconjunto de CON-1) ----


def test_salida_tiene_los_campos_del_subconjunto_con_1():
    informe = _evaluar()

    for clave in ("repo", "commit", "inicio", "fin", "duracion_total_s", "estado", "codigo_salida", "modo"):
        assert clave in informe
    assert informe["estado"] in ("pass", "fail")
    assert [e["nombre"] for e in informe["etapas"]] == [
        "formato_conventional_commits",
        "sin_mezclar_capas",
        "tamano_pr",
    ]
    for etapa in informe["etapas"]:
        assert {"etapa", "nombre", "estado", "duracion_s", "codigo_salida"} <= set(etapa)


# ---- Lectura real desde git ----


def _git(repo, *args):
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        text=True,
        env=_entorno_sin_git_de_hook(),
    )


def test_lectura_desde_git_real_detecta_formato_y_capas(monkeypatch, tmp_path):
    # Un hook pre-push exporta GIT_DIR/GIT_INDEX_FILE: sin quitarlos, estos git tocan el repo del hook (#213).
    for variable in VARIABLES_GIT_DE_HOOK:
        monkeypatch.delenv(variable, raising=False)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "develop")
    toplevel = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],
        check=True,
        capture_output=True,
        text=True,
        env=_entorno_sin_git_de_hook(),
    ).stdout.strip()
    assert toplevel == str(repo.resolve())
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "user.email", "test@test.local")
    (repo / "src").mkdir()
    (repo / "scripts").mkdir()
    (repo / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "chore(base): inicial")
    _git(repo, "checkout", "-q", "-b", "feat/x")
    (repo / "src" / "b.py").write_text("y = 2\n", encoding="utf-8")
    (repo / "scripts" / "c.py").write_text("z = 3\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "Arreglo sin formato")

    commits = leer_commits("develop", "feat/x", cwd=repo)
    numstat = leer_numstat("develop", "feat/x", cwd=repo)
    informe = evaluar(commits, numstat, "", "c" * 40, AHORA, AHORA, 0.1)

    assert len(commits) == 1
    assert commits[0].asunto == "Arreglo sin formato"
    assert "formato_conventional_commits" in _nombres_fallidos(informe)
    assert "sin_mezclar_capas" in _nombres_fallidos(informe)
    assert informe["codigo_salida"] == 1
