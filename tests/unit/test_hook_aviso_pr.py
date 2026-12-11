"""tests/unit/test_hook_aviso_pr.py — Aviso previo a `gh pr create` (CI-8, #213)."""

import io
import json

import pytest

from scripts import hook_aviso_pr as hook
from scripts.verificar_politica_pr import Commit

HASH = "a" * 40


@pytest.fixture
def rango(monkeypatch):
    """Sustituye la lectura de git: devuelve los commits y el numstat que fije cada test."""
    datos = {"commits": [Commit(HASH, "feat(x): algo", 1, ("src/x.py",))], "numstat": [(10, 0, "src/x.py")]}
    datos["refs"] = []

    def _commits(base, head, cwd=None):
        datos["refs"].append((base, head, cwd))
        return datos["commits"]

    monkeypatch.setattr(hook, "leer_commits", _commits)
    monkeypatch.setattr(hook, "leer_numstat", lambda base, head, cwd=None: datos["numstat"])
    return datos


def _evento(comando: str, cwd: str = "/repo") -> dict:
    return {"tool_name": "Bash", "cwd": cwd, "tool_input": {"command": comando}}


@pytest.mark.parametrize(
    "comando",
    ["git status", "gh pr view 3", 'echo "gh pr create"', "git commit -m 'antes de gh pr create'"],
)
def test_ignora_lo_que_no_es_gh_pr_create(comando, rango):
    assert hook.aviso_para(_evento(comando)) is None
    assert rango["refs"] == []


def test_sin_incumplimientos_no_avisa_y_compara_contra_la_rama_remota(rango):
    assert hook.aviso_para(_evento("cd x && gh pr create --base develop --head rama --title t")) is None
    assert rango["refs"] == [("origin/develop", "rama", "/repo")]


def test_avisa_formato_capas_y_tamano(rango):
    rango["commits"] = [Commit(HASH, "arreglos varios", 1, ("src/x.py", "scripts/y.py"))]
    rango["numstat"] = [(600, 0, "src/x.py")]

    aviso = hook.aviso_para(_evento('gh pr create -B develop --body "sin justificar"'))

    assert aviso is not None
    for esperado in ("formato_conventional_commits", "sin_mezclar_capas", "tamano_pr", HASH[:10]):
        assert esperado in aviso


def test_la_justificacion_del_cuerpo_evita_el_aviso_de_tamano(rango, tmp_path):
    rango["numstat"] = [(600, 0, "src/x.py")]
    (tmp_path / "cuerpo.md").write_text("Resumen\n\nTamaño justificado: migración\n", encoding="utf-8")

    assert hook.aviso_para(_evento('gh pr create --body="Tamaño justificado: migración"')) is None
    assert hook.aviso_para(_evento("gh pr create --body-file cuerpo.md", cwd=str(tmp_path))) is None
    assert "tamano_pr" in str(hook.aviso_para(_evento("gh pr create")))


def test_otro_repositorio_no_se_revisa(rango):
    assert hook.aviso_para(_evento("gh pr create -R datamaq-automation/www-datamaq")) is None
    assert rango["refs"] == []


def test_un_heredoc_con_comillas_sueltas_no_impide_el_aviso(rango):
    rango["commits"] = [Commit(HASH, "arreglos", 1, ())]

    assert "formato" in str(hook.aviso_para(_evento("gh pr create --body \"$(cat <<EOF\nit's\nEOF\n)")))


def _correr_main(monkeypatch, capsys, entrada: str):
    monkeypatch.setattr("sys.stdin", io.StringIO(entrada))
    return hook.main(), capsys.readouterr()


def test_main_informa_al_agente_sin_bloquear(monkeypatch, capsys, rango):
    rango["commits"] = [Commit(HASH, "arreglos", 1, ())]

    codigo, salida = _correr_main(monkeypatch, capsys, json.dumps(_evento("gh pr create")))

    cuerpo = json.loads(salida.out)["hookSpecificOutput"]
    assert codigo == 0
    assert cuerpo["hookEventName"] == "PreToolUse"
    assert "formato_conventional_commits" in cuerpo["additionalContext"]
    assert "permissionDecision" not in cuerpo


@pytest.mark.parametrize("entrada", ["", "no es json", "[]"])
def test_main_no_falla_con_entradas_invalidas(monkeypatch, capsys, entrada):
    codigo, salida = _correr_main(monkeypatch, capsys, entrada)

    assert (codigo, salida.out) == (0, "")
