"""tests/unit/test_deploy_smoke_publico.py — Prueba de humo pública: avisa, no revierte (#401)."""

from pathlib import Path

import pytest

from tests.fakes.deploy_local import DespliegueLocal, informe_valido


@pytest.fixture
def deploy(tmp_path: Path) -> DespliegueLocal:
    d = DespliegueLocal(tmp_path)
    # Sin seguimiento: el checkout del tag lo conserva. El python falso del venv no lo ejecuta.
    (d.remoto / "scripts" / "smoke_post_deploy.py").write_text("# stub\n", encoding="utf-8")
    return d


def _smoke(deploy: DespliegueLocal) -> list[str]:
    return [linea for linea in deploy.llamadas if linea.startswith("smoke ")]


@pytest.mark.parametrize(
    ("entorno", "url"),
    [
        ("produccion", "https://api.datamaq.com.ar/health/ready"),
        ("staging", "https://api-dev.datamaq.com.ar/health/ready"),
    ],
)
def test_corre_contra_la_url_publica_del_entorno(deploy: DespliegueLocal, tmp_path: Path, entorno, url):
    if entorno == "staging":
        deploy._git("branch", "develop")
    destino = tmp_path / "informe.json"

    r = deploy.correr("v2026.11.28", "--entorno", entorno, "--salida", str(destino))

    assert r.returncode == 0, r.stderr
    assert [linea.split()[1] for linea in _smoke(deploy)] == [url]
    assert informe_valido(destino)["smoke_publico"] == "ok"


def test_si_falla_avisa_pero_no_revierte(deploy: DespliegueLocal, tmp_path: Path):
    destino = tmp_path / "informe.json"

    r = deploy.correr("v2026.11.28", "--salida", str(destino), SMOKE_FALLA="1")

    assert r.returncode == 0, r.stderr
    assert "prueba de humo pública falló" in r.stderr
    informe = informe_valido(destino)
    assert (informe["smoke_publico"], informe["rollback"]["ejecutado"]) == ("fallido", False)


@pytest.mark.parametrize("caso", [{"CERT_FALLA": "1"}, {"DEPLOY_PUBLIC_HEALTH_URL": ""}])
def test_no_corre_si_la_certificacion_fallo_o_esta_desactivada(deploy: DespliegueLocal, tmp_path: Path, caso):
    destino = tmp_path / "informe.json"

    deploy.correr("v2026.11.28", "--salida", str(destino), **caso)

    assert _smoke(deploy) == []
    assert informe_valido(destino)["smoke_publico"] is None
