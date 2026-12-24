"""tests/unit/test_deploy_workflows.py — Validación de puertos y fuentes de verdad en workflows de deploy.

Los disparadores se comparan parseando el YAML, no buscando texto: un `push:` comentado dentro de
`on:` (que deja `deploy.yml` para reactivarlo) no es un disparador y no tiene que contar.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

RAIZ = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = RAIZ / ".github" / "workflows"
DEPLOY_YML = WORKFLOWS_DIR / "deploy.yml"
DEPLOY_STAGING_YML = WORKFLOWS_DIR / "deploy-staging.yml"
CI_YML = WORKFLOWS_DIR / "ci.yml"
CI_NIGHTLY_YML = WORKFLOWS_DIR / "ci-nightly.yml"

# Todos los workflows corren en runners estándar de GitHub (ubuntu-latest) al ser repositorio público.
WORKFLOWS_PERMITIDOS_UBUNTU = {"deploy.yml", "deploy-staging.yml", "ci.yml", "ci-nightly.yml"}
RUNNER_REQUERIDO_CI = "ubuntu-latest"


def _disparadores(ruta: Path) -> dict:
    """Disparadores reales del workflow, parseando el YAML.

    PyYAML interpreta la clave `on` como booleano True (YAML 1.1); se acepta cualquiera de las dos.
    Devuelve `{nombre_del_evento: configuración}`.
    """
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    on = datos.get("on", datos.get(True))
    if on is None:
        return {}
    if isinstance(on, str):
        return {on: None}
    if isinstance(on, list):
        return {evento: None for evento in on}
    return dict(on)


def _extraer_health_url_deploy_yml() -> str | None:
    """Extrae la URL de health check de producción configurada en deploy.yml."""
    contenido = DEPLOY_YML.read_text(encoding="utf-8")
    match = re.search(r"DEPLOY_HEALTH_URL:\s*(https?://[^\s]+)", contenido)
    return match.group(1) if match else None


def _extraer_health_url_deploy_staging_yml() -> str | None:
    """Extrae DEPLOY_HEALTH_URL configurada en deploy-staging.yml."""
    contenido = DEPLOY_STAGING_YML.read_text(encoding="utf-8")
    match = re.search(r"DEPLOY_HEALTH_URL:\s*(https?://[^\s]+)", contenido)
    return match.group(1) if match else None


def test_deploy_yml_solo_produccion_puerto_8885():
    """deploy.yml despliega solo producción (8885); staging vive en deploy-staging.yml."""
    assert DEPLOY_YML.exists(), "Falta .github/workflows/deploy.yml"
    url = _extraer_health_url_deploy_yml()

    assert url is not None, "No se encontró health_url en deploy.yml"
    assert ":8885/" in url, f"Producción en deploy.yml debe usar puerto 8885, se encontró: {url}"
    assert url == "http://localhost:8885/health/ready"
    assert ":8000" not in url, "Producción en deploy.yml tiene residuo de puerto 8000"

    contenido = DEPLOY_YML.read_text(encoding="utf-8")
    assert ":8886/" not in contenido, "deploy.yml no debe definir el puerto de staging (va en deploy-staging.yml)"
    assert "workflow_run" not in _disparadores(DEPLOY_YML), "deploy.yml ya no debe depender de workflow_run"


def test_deploy_yml_se_dispara_solo_a_mano():
    """Decisión 2026-11-21 (decisions/2026-11-21_deploys-manuales-por-devops.md): deploy manual.

    Solo `workflow_dispatch`. Sin `push` ni `workflow_run`, aunque el bloque `push` esté comentado
    en el archivo para reactivarlo.
    """
    assert set(_disparadores(DEPLOY_YML)) == {"workflow_dispatch"}


def test_deploy_staging_yml_puerto_8886():
    """deploy-staging.yml debe tener DEPLOY_HEALTH_URL con puerto 8886."""
    assert DEPLOY_STAGING_YML.exists(), "Falta .github/workflows/deploy-staging.yml"
    url = _extraer_health_url_deploy_staging_yml()

    assert url is not None, "No se encontró DEPLOY_HEALTH_URL en deploy-staging.yml"
    assert ":8886/" in url, f"deploy-staging.yml debe usar puerto 8886, se encontró: {url}"
    assert url == "http://localhost:8886/health/ready"


def test_smoke_post_deploy_urls_publicas_en_workflows():
    """Ambos workflows deben ejecutar smoke tests contra las URLs públicas oficiales."""
    contenido_prod = DEPLOY_YML.read_text(encoding="utf-8")
    contenido_staging = DEPLOY_STAGING_YML.read_text(encoding="utf-8")

    assert "https://api.datamaq.com.ar/health/ready" in contenido_prod
    assert "https://api-dev.datamaq.com.ar/health/ready" in contenido_staging
    assert "scripts/smoke_post_deploy.py" in contenido_prod
    assert "scripts/smoke_post_deploy.py" in contenido_staging
    assert "refs/heads/main" in contenido_prod
    assert "refs/heads/develop" in contenido_staging


def test_ci_yml_corre_en_pr_a_develop_y_main():
    """Decisión 2026-11-27: CI obligatorio en cada PR a develop y a main (y reusable vía workflow_call)."""
    disparadores = _disparadores(CI_YML)

    assert set(disparadores) == {"pull_request", "workflow_call"}
    assert disparadores["pull_request"]["branches"] == ["develop", "main"]


def test_ci_yml_cancela_el_run_anterior_de_la_misma_rama():
    """El runner corre de a un job: un push nuevo al PR cancela el run viejo en vez de encolarse."""
    datos = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))

    assert datos["concurrency"] == {
        "group": "ci-${{ github.head_ref || github.ref_name }}",
        "cancel-in-progress": True,
    }


def test_workflows_manuales_solo_workflow_dispatch():
    """Staging se dispara exclusivamente a mano: solo `workflow_dispatch`, sin schedule ni push."""
    assert set(_disparadores(DEPLOY_STAGING_YML)) == {"workflow_dispatch"}, (
        f"{DEPLOY_STAGING_YML.name} debe ser solo manual"
    )


def _extraer_inconsistencias_runners(
    workflows_dir: Path,
    permitidos_ubuntu: set[str],
    runner_requerido: list[str],
) -> list[str]:
    """Valida que los workflows fuera de permitidos_ubuntu usen exactamente runner_requerido."""
    inconsistencias = []
    for yml_path in sorted(workflows_dir.glob("*.yml")):
        datos = yaml.safe_load(yml_path.read_text(encoding="utf-8"))
        if not datos or "jobs" not in datos:
            continue
        es_permitido = yml_path.name in permitidos_ubuntu
        for job_id, job in datos["jobs"].items():
            if "uses" in job and "runs-on" not in job:
                continue
            runs_on = job.get("runs-on")
            if es_permitido:
                continue
            if runs_on != runner_requerido:
                inconsistencias.append(
                    f"{yml_path.name}:{job_id} usa 'runs-on: {runs_on}', se requiere {runner_requerido}"
                )
    return inconsistencias


def test_ningun_workflow_de_ci_en_runners_de_github():
    """Todos los workflows deben correr en runners estándar de GitHub (ubuntu-latest)."""
    assert WORKFLOWS_DIR.exists(), f"No existe el directorio {WORKFLOWS_DIR}"
    inconsistencias = _extraer_inconsistencias_runners(
        workflows_dir=WORKFLOWS_DIR,
        permitidos_ubuntu=set(),
        runner_requerido=RUNNER_REQUERIDO_CI,
    )
    assert not inconsistencias, "Workflows con runners no autorizados:\n" + "\n".join(inconsistencias)


def test_vigilancia_runners_falla_si_hay_workflow_no_autorizado(tmp_path: Path):
    """Caso de prueba negativo: el verificador debe detectar si un workflow usa un runner distinto."""
    wf_ficticio = tmp_path / "nuevo-ci.yml"
    wf_ficticio.write_text(
        """name: Ficticio
jobs:
  test:
    runs-on: self-hosted
    steps:
      - run: echo hola
""",
        encoding="utf-8",
    )
    inconsistencias = _extraer_inconsistencias_runners(
        workflows_dir=tmp_path,
        permitidos_ubuntu=set(),
        runner_requerido=RUNNER_REQUERIDO_CI,
    )
    assert len(inconsistencias) == 1
    assert "nuevo-ci.yml:test usa 'runs-on: self-hosted'" in inconsistencias[0]


def test_todos_los_jobs_de_ci_tienen_timeout_minutes():
    """Issue #397: Todo job en ci.yml debe declarar timeout-minutes para evitar slots colgados."""
    datos = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    jobs = datos.get("jobs", {})
    assert jobs, "ci.yml no contiene jobs"
    for job_id, job in jobs.items():
        assert "timeout-minutes" in job, f"Job '{job_id}' en ci.yml no declara 'timeout-minutes' (#397)"
        assert isinstance(job["timeout-minutes"], int) and job["timeout-minutes"] > 0


def test_ci_declara_concurrencia_con_cancel_in_progress():
    """Issue #397: CI debe cancelar ejecuciones anteriores si se empuja un nuevo commit al PR."""
    datos = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))
    concurrency = datos.get("concurrency")
    assert concurrency is not None, "ci.yml debe declarar bloque 'concurrency' (#397)"
    assert concurrency.get("cancel-in-progress") is True


def test_ci_nightly_corre_en_runner_autoalojado_con_gauntlet_unificado():
    """Issue #383 (GAU-6): ci-nightly.yml debe correr en datamaq-ci, usar scripts/gauntlet.sh y checkout homogeneizado."""
    assert CI_NIGHTLY_YML.exists(), "Falta .github/workflows/ci-nightly.yml"
    contenido = CI_NIGHTLY_YML.read_text(encoding="utf-8")
    datos = yaml.safe_load(contenido)

    job = datos["jobs"]["test-fresh-deps"]
    assert job["runs-on"] == RUNNER_REQUERIDO_CI, f"ci-nightly debe correr en {RUNNER_REQUERIDO_CI}"
    assert "timeout-minutes" in job, "ci-nightly debe definir timeout-minutes"
    assert "bash scripts/gauntlet.sh" in contenido, "ci-nightly debe invocar scripts/gauntlet.sh"
    assert "actions/checkout@v4" not in contenido, "ci-nightly no debe mezclar actions/checkout@v4"
    assert "actions/checkout@v7" in contenido, "ci-nightly debe usar actions/checkout@v7"


def test_ci_nightly_schedule_y_pytest_randomly():
    """Issue #398 (CI-5): ci-nightly.yml debe tener schedule semanal y workflow_dispatch, e instalar pytest-randomly."""
    assert CI_NIGHTLY_YML.exists(), "Falta .github/workflows/ci-nightly.yml"
    disparadores = _disparadores(CI_NIGHTLY_YML)
    assert "workflow_dispatch" in disparadores, "ci-nightly debe soportar workflow_dispatch"
    assert "schedule" in disparadores, "ci-nightly debe tener schedule (#398)"

    # Cron semanal los domingos 03:00 ART (06:00 UTC)
    cron_configs = disparadores["schedule"]
    assert any(c.get("cron") == "0 6 * * 0" for c in cron_configs), "ci-nightly debe correr domingos 06:00 UTC"

    contenido = CI_NIGHTLY_YML.read_text(encoding="utf-8")
    assert "pytest-randomly" in contenido, "ci-nightly debe instalar pytest-randomly (#398)"
    assert "publicar_step_summary.py" in contenido, "ci-nightly debe publicar en Step Summary (#398)"


def test_ci_nightly_instala_dev_sin_restriccion_contra_el_lock():
    """#451: con "-c requirements.lock" pip falla ("Constraints cannot have extras") y no instala nada."""
    contenido = CI_NIGHTLY_YML.read_text(encoding="utf-8")
    assert "grep -v '^-c ' requirements-dev.txt" in contenido
    assert "-r requirements-dev.txt" not in contenido.split("run: |", 1)[1].split("benchmark-latencia", 1)[0]


def test_ci_nightly_instala_en_un_venv_nuevo_por_corrida():
    """#398: en el Python persistente del runner pip da por buenas las versiones viejas y no prueba las nuevas."""
    instalacion = CI_NIGHTLY_YML.read_text(encoding="utf-8").split("run: |", 1)[1].split("- name:", 1)[0]
    assert 'rm -rf "$VENV_DIR"' in instalacion
    assert 'python3 -m venv "$VENV_DIR"' in instalacion
    assert '>> "$GITHUB_PATH"' in instalacion
    assert "--break-system-packages" not in instalacion


def test_ci_yml_sin_cache_ni_artefactos_de_actions():
    """Issue #396 (CI-3): cache: pip nativo de setup-python, Step Summary y ningún artefacto salvo la cobertura.

    Excepción del 2026-12-24 (decisión técnica del padre): unir la cobertura de las partes necesita pasar un archivo entre
    jobs. El repo es público y los artefactos los descarga cualquiera: solo rutas y líneas, con retención de 1 día.
    """
    contenido = CI_YML.read_text(encoding="utf-8")
    subidas = [
        (job_id, paso)
        for job_id, job in yaml.safe_load(contenido)["jobs"].items()
        for paso in job["steps"]
        if "actions/upload-artifact" in paso.get("uses", "")
    ]
    assert [job_id for job_id, _ in subidas] == ["unitarios"]
    assert contenido.count("actions/upload-artifact@") == 1
    assert subidas[0][1]["with"] == {
        "name": "cobertura-${{ matrix.parte }}",
        "path": "reports/cobertura.${{ matrix.parte }}",
        "if-no-files-found": "error",
        "retention-days": 1,
        "overwrite": True,
    }
    assert 'cache: "pip"' in contenido or "cache: pip" in contenido, "ci.yml debe usar cache: pip en setup-python"
    assert "publicar_step_summary.py" in contenido, "ci.yml debe publicar en Step Summary (#396)"


def test_formatear_markdown_step_summary():
    """Issue #396: El formateador de Step Summary produce una tabla Markdown estructurada."""
    from scripts.publicar_step_summary import formatear_markdown

    resumen_mock = {
        "estado": "pass",
        "duracion_total_s": 245.5,
        "modo": "full",
        "commit": "abc123456789",
        "load_inicial": "4.20 5.10 4.80",
        "etapas": [
            {"numero": "0", "nombre": "guard_secrets", "estado": "pass", "duracion_s": 0.05, "load_promedio": "4.20"},
            {
                "numero": "4",
                "nombre": "tests_unitarios",
                "estado": "pass",
                "duracion_s": 180.2,
                "load_promedio": "6.50",
            },
        ],
        "tests": {"total": 4429, "pasados": 4429, "fallidos": 0, "salteados": 54},
        "cobertura": {"lineas_pct": "90.9", "ramas_pct": "88.5"},
        "fallidos": [],
    }

    md = formatear_markdown(resumen_mock)
    assert "## ⚡ Gauntlet Unificado — ✅ APROBADO" in md
    assert "| 0 | guard_secrets | ✓ PASS | 0.05s | 4.20 |" in md
    assert "Total Tests:** `4429`" in md
    assert "Cobertura Global:** `90.9%`" in md


def test_docs_deploy_existe_y_sin_referencias_a_docs_cd():
    """Issue #405 (DEV-6): docs/deploy.md debe existir y scripts/ no debe referenciar docs/CD.md inexistente."""
    docs_deploy = RAIZ / "docs" / "deploy.md"
    assert docs_deploy.exists(), "docs/deploy.md debe existir (#405)"

    scripts_dir = RAIZ / "scripts"
    for script_path in scripts_dir.glob("*.sh"):
        contenido = script_path.read_text(encoding="utf-8")
        assert "docs/CD.md" not in contenido, (
            f"{script_path.name} contiene referencia a docs/CD.md inexistente. Usar docs/deploy.md (#405)."
        )


def test_deploy_server_main_sin_fetch_forzado_ni_reset_hard():
    """En producción (main), deploy-server.sh debe usar fetch sin '+' y merge --ff-only estricto."""
    script = (RAIZ / "scripts" / "deploy-server.sh").read_text(encoding="utf-8")
    match = re.search(
        r'if \[ "\$DEPLOY_BRANCH" = "main" \]; then\n(?P<bloque_main>.*?)\n\s*else\b',
        script,
        re.DOTALL,
    )
    assert match is not None, "deploy-server.sh debe separar el bloque estricto de main del de staging (develop)"
    bloque_main = match.group("bloque_main")
    assert "+$DEPLOY_BRANCH" not in bloque_main and "+main" not in bloque_main, (
        "El bloque de main no debe usar '+' en fetch"
    )
    assert "reset --hard" not in bloque_main, "El bloque de main no debe usar reset --hard"
    assert 'merge --ff-only "origin/$DEPLOY_BRANCH"' in bloque_main


CHECK_REQUERIDO = "Gauntlet (integridad, ruff, pyright, unit, cobertura, integración)"


def _verificar_resultado(**resultados: str) -> int:
    """Corre el paso real del job final con los resultados que GitHub le pasaría."""
    paso = yaml.safe_load(CI_YML.read_text(encoding="utf-8"))["jobs"]["gauntlet"]["steps"][0]
    base = dict.fromkeys(("CONTROLES", "ALCANCE", "UNITARIOS", "INTEGRACION"), "success") | {"SOLO_DOCS": "false"}
    assert set(paso["env"]) == set(base)
    entorno = {"PATH": os.environ["PATH"], **base, **resultados}
    return subprocess.run(["bash", "-e", "-c", paso["run"]], env=entorno, capture_output=True, check=False).returncode


def test_el_check_requerido_espera_a_todos_los_jobs_y_corre_siempre():
    """La protección de develop exige este nombre: un job nuevo tiene que entrar en `needs`."""
    contenido = CI_YML.read_text(encoding="utf-8")
    jobs = yaml.safe_load(contenido)["jobs"]
    final = jobs["gauntlet"]
    assert final["name"] == CHECK_REQUERIDO
    assert set(final["needs"]) == set(jobs) - {"gauntlet"}
    assert final["if"] == "always()"
    assert "continue-on-error" not in contenido


def test_el_check_requerido_da_verde_solo_si_todo_paso():
    assert _verificar_resultado() == 0
    assert _verificar_resultado(SOLO_DOCS="true", UNITARIOS="skipped", INTEGRACION="skipped") == 0


@pytest.mark.parametrize("parte", ["CONTROLES", "ALCANCE", "UNITARIOS", "INTEGRACION"])
@pytest.mark.parametrize("resultado", ["failure", "cancelled", "skipped", ""])
@pytest.mark.parametrize("solo_docs", ["false", ""])
def test_el_check_requerido_da_rojo_si_una_parte_no_paso(parte: str, resultado: str, solo_docs: str):
    assert _verificar_resultado(**{parte: resultado, "SOLO_DOCS": solo_docs}) != 0


@pytest.mark.parametrize("parte", ["CONTROLES", "UNITARIOS"])
def test_en_un_pr_de_documentacion_una_falla_tambien_da_rojo(parte: str):
    resultados = {"UNITARIOS": "skipped", "INTEGRACION": "skipped", parte: "failure"}
    assert _verificar_resultado(SOLO_DOCS="true", **resultados) != 0


def test_las_partes_cubren_todas_las_etapas_y_coinciden_con_la_union():
    contenido = CI_YML.read_text(encoding="utf-8")
    partes = yaml.safe_load(contenido)["jobs"]["unitarios"]["strategy"]["matrix"]["parte"]
    total = len(partes)
    assert partes == list(range(1, total + 1))
    assert f"--parte=${{{{ matrix.parte }}}}/{total}" in contenido
    assert f"--unir-cobertura={total}" in contenido
    assert "--etapas=0,1,2,3,6" in contenido
    assert "--etapas=5" in contenido
