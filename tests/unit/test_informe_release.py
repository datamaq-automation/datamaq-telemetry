"""tests/unit/test_informe_release.py — Tests unitarios para scripts/informe_release.py (#404, DEV-5)."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from scripts.informe_release import (
    ErrorVerificacionCI,
    detectar_cambios_infraestructura,
    detectar_cambios_openapi,
    detectar_cambios_settings,
    detectar_migraciones,
    generar_informe,
    main,
    obtener_commits_en_rango,
    renderizar_markdown,
    verificar_ci_commits,
)


def test_obtener_commits_en_rango_parsea_salida_git():
    salida_falsa = "abcdef0123456789\tfeat: nueva funcionalidad\n1234567890abcdef\tfix: correccion de bug menor\n"
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=salida_falsa, stderr="")
        commits = obtener_commits_en_rango("origin/main", "origin/develop")
        assert len(commits) == 2
        assert commits[0]["sha"] == "abcdef0123456789"
        assert commits[0]["sha_corto"] == "abcdef0"
        assert commits[0]["mensaje"] == "feat: nueva funcionalidad"


COMMIT = {"sha": "merge01", "sha_corto": "merge01", "mensaje": "feat: x (#1)"}
CI_YML = ".github/workflows/ci.yml"


def _gh_falso(*, merge="merge01", arbol="arbol01", runs=None):
    """Responde las tres consultas del gate; por defecto, un PR mergeado con CI verde y árbol idéntico."""
    if runs is None:
        runs = [{"path": CI_YML, "event": "pull_request", "conclusion": "success"}]

    def responder(ruta: str):
        if ruta.endswith("/pulls"):
            return [{"merge_commit_sha": merge, "merged_at": "2026-12-01T00:00:00Z", "head": {"sha": "head01"}}]
        if "/git/commits/" in ruta:
            return {"tree": {"sha": arbol}}
        return {"workflow_runs": runs}

    return responder


@pytest.mark.parametrize(
    ("respuestas", "estado"),
    [
        ({}, "success"),
        ({"merge": "otro"}, "sin_pr"),
        ({"arbol": "otro"}, "arbol_distinto"),
        ({"runs": []}, "sin_run"),
        ({"runs": [{"path": CI_YML, "event": "pull_request", "conclusion": "failure"}]}, "failure"),
        ({"runs": [{"path": CI_YML, "event": "pull_request", "conclusion": None}]}, "in_progress"),
        # Un run verde de otro workflow (p. ej. el Nightly) no cuenta.
        (
            {"runs": [{"path": ".github/workflows/ci-nightly.yml", "event": "schedule", "conclusion": "success"}]},
            "sin_run",
        ),
    ],
)
def test_verificar_ci_commits_usa_el_run_del_head_del_pr(respuestas, estado):
    with (
        patch("scripts.informe_release._gh_api", side_effect=_gh_falso(**respuestas)),
        patch("scripts.informe_release._arbol_de", return_value="arbol01"),
    ):
        sin_ci, estados = verificar_ci_commits([COMMIT])

    assert estados == {"merge01": estado}
    assert sin_ci == ([] if estado == "success" else ["merge01"])


def test_sin_gh_falla_en_vez_de_aprobar():
    with patch("shutil.which", return_value=None), pytest.raises(ErrorVerificacionCI, match="gh no está disponible"):
        verificar_ci_commits([COMMIT])


@pytest.mark.parametrize(
    "resultado",
    [
        {"return_value": MagicMock(returncode=1, stdout="", stderr="dial tcp: i/o timeout")},
        {"return_value": MagicMock(returncode=0, stdout="no es json", stderr="")},
        {"side_effect": subprocess.TimeoutExpired(cmd="gh", timeout=20)},
    ],
)
def test_consulta_fallida_falla_tras_tres_intentos(resultado):
    with (
        patch("shutil.which", return_value="/bin/gh"),
        patch("time.sleep"),
        patch("subprocess.run", **resultado) as mock_run,
        pytest.raises(ErrorVerificacionCI, match="falló la consulta"),
    ):
        verificar_ci_commits([COMMIT])

    assert mock_run.call_count == 3


def test_main_sale_con_codigo_2_si_no_puede_verificar(capsys):
    with (
        patch("sys.argv", ["informe_release.py", "a", "b"]),
        patch("scripts.informe_release.obtener_commits_en_rango", return_value=[COMMIT]),
        patch("shutil.which", return_value=None),
    ):
        assert main() == 2

    salida = capsys.readouterr()
    assert "gh no está disponible" in salida.err
    assert "APROBADO" not in salida.out


def test_el_gate_mira_solo_la_linea_principal():
    with patch("subprocess.run", return_value=MagicMock(returncode=0, stdout="", stderr="")) as mock_run:
        obtener_commits_en_rango("a", "b", solo_primer_padre=True)

    assert "--first-parent" in mock_run.call_args.args[0]


def test_ignorar_ci_no_se_muestra_como_aprobado():
    with (
        patch("scripts.informe_release.obtener_commits_en_rango", return_value=[]),
        patch("scripts.informe_release.detectar_migraciones", return_value=[]),
        patch("scripts.informe_release.detectar_cambios_settings", return_value=[]),
        patch("scripts.informe_release.detectar_cambios_infraestructura", return_value=[]),
        patch("scripts.informe_release.detectar_cambios_openapi", return_value=False),
    ):
        informe = generar_informe("a", "b", ignorar_ci=True)

    md = renderizar_markdown(informe)
    assert "NO VERIFICADO" in md
    assert "APROBADO" not in md


def test_detectar_migraciones_atributos():
    diff_salida = "alembic/versions/rev1_expansion.py\nalembic/versions/rev2_contraccion.py\n"
    contenido_rev1 = "def upgrade():\n    op.add_column('telemetria_energy', sa.Column('x', sa.Integer))\n"
    contenido_rev2 = "CONTRACCION = True\ndef upgrade():\n    op.execute('PARTITION BY RANGE (k)')\n"

    def mock_show(cmd, **kwargs):
        archivo = cmd[-1]
        if "rev1" in archivo:
            return MagicMock(returncode=0, stdout=contenido_rev1)
        return MagicMock(returncode=0, stdout=contenido_rev2)

    with patch("subprocess.run") as mock_run:
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout=diff_salida, stderr=""),
            mock_show(["git", "show", "ref:alembic/versions/rev1_expansion.py"]),
            mock_show(["git", "show", "ref:alembic/versions/rev2_contraccion.py"]),
        ]
        with patch("os.path.exists", return_value=False):
            migraciones = detectar_migraciones("origin/main", "HEAD")
            assert len(migraciones) == 2
            assert migraciones[0]["toca_tablas_grandes"] is True
            assert migraciones[0]["es_contraccion"] is False
            assert migraciones[1]["es_contraccion"] is True
            assert migraciones[1]["requiere_ddl_exclusivo"] is True


def test_detectar_cambios_settings_identifica_nuevos_campos():
    diff_salida = (
        "--- a/src/infrastructure/settings/config.py\n"
        "+++ b/src/infrastructure/settings/config.py\n"
        "@@ -10,2 +10,4 @@ class Settings(BaseSettings):\n"
        "+    nueva_variable_api: str = 'default'\n"
        "+    puerto_custom_mqtt: int = 1883\n"
    )
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=diff_salida, stderr="")
        campos = detectar_cambios_settings("origin/main", "origin/develop")
        assert "nueva_variable_api" in campos
        assert "puerto_custom_mqtt" in campos


def test_detectar_infraestructura_y_openapi():
    with patch("subprocess.run") as mock_run:
        mock_run.side_effect = [
            MagicMock(
                returncode=0,
                stdout="deploy/systemd/telemetry.service\nrequirements.lock\n",
            ),
            MagicMock(returncode=0, stdout="specs/openapi.json\n"),
        ]
        infra = detectar_cambios_infraestructura("a", "b")
        openapi = detectar_cambios_openapi("a", "b")
        assert len(infra) == 2
        assert openapi is True


def test_renderizar_markdown_contiene_secciones():
    informe = {
        "aprobado": True,
        "desde": "v2026.11.01",
        "hasta": "v2026.11.28",
        "total_commits": 5,
        "sin_ci_verde": [],
        "estados_ci": {},
        "migraciones": [
            {
                "nombre": "rev1.py",
                "es_contraccion": False,
                "requiere_ddl_exclusivo": False,
                "toca_tablas_grandes": False,
            }
        ],
        "nuevos_settings": ["VAR_TEST"],
        "infraestructura_modificada": ["requirements.lock"],
        "cambio_openapi": False,
    }
    md = renderizar_markdown(informe)
    assert "# Informe Automático de Release" in md
    assert "✅ APROBADO" in md
    assert "rev1.py" in md
    assert "VAR_TEST" in md
    assert "requirements.lock" in md


def test_cli_main_rechaza_commits_sin_ci_verde(tmp_path: Path):
    with (
        patch(
            "scripts.informe_release.generar_informe",
            return_value={
                "aprobado": False,
                "desde": "a",
                "hasta": "b",
                "total_commits": 1,
                "sin_ci_verde": ["deadbeef123"],
                "estados_ci": {"deadbeef123": "failure"},
                "migraciones": [],
                "nuevos_settings": [],
                "infraestructura_modificada": [],
                "cambio_openapi": False,
            },
        ),
        patch("sys.argv", ["informe_release.py", "origin/main", "origin/develop"]),
    ):
        codigo = main()
        assert codigo == 1


def test_cli_main_ignorar_ci_rojo_retorna_cero(tmp_path: Path):
    archivo_json = tmp_path / "informe.json"
    archivo_md = tmp_path / "informe.md"
    with (
        patch(
            "scripts.informe_release.generar_informe",
            return_value={
                "aprobado": True,
                "desde": "a",
                "hasta": "b",
                "total_commits": 1,
                "sin_ci_verde": [],
                "estados_ci": {},
                "migraciones": [],
                "nuevos_settings": [],
                "infraestructura_modificada": [],
                "cambio_openapi": False,
            },
        ),
        patch(
            "sys.argv",
            [
                "informe_release.py",
                "origin/main",
                "origin/develop",
                "--json-salida",
                str(archivo_json),
                "--md-salida",
                str(archivo_md),
            ],
        ),
    ):
        codigo = main()
        assert codigo == 0
        assert archivo_json.exists()
        assert archivo_md.exists()
