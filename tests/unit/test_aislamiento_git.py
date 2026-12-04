"""tests/unit/test_aislamiento_git.py — Regresión #413: la suite no hereda las variables GIT_* de un hook (escribirían en el repo real)."""

import os
import subprocess
import sys
from pathlib import Path

from scripts.verificar_politica_pr import VARIABLES_GIT_DE_HOOK

RAIZ = Path(__file__).resolve().parents[2]


def test_conftest_quita_las_variables_git_del_hook(tmp_path: Path):
    entorno = {**os.environ, **dict.fromkeys(VARIABLES_GIT_DE_HOOK, str(tmp_path))}
    codigo = "import os, tests.conftest; print([v for v in os.environ if v in tests.conftest.VARIABLES_GIT_DE_HOOK])"

    r = subprocess.run(
        [sys.executable, "-c", codigo], cwd=RAIZ, env=entorno, capture_output=True, text=True, check=True
    )

    assert r.stdout.strip().splitlines()[-1] == "[]"
