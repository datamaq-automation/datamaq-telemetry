"""tests/unit/test_nilm_systemd_units.py — Directivas clave de las unidades systemd del timer NILM.

Las unidades son INI con claves de systemd: se parsean con configparser sin interpolación y sin
normalizar mayúsculas. Verifica lo que DevOps depende: usuario sin privilegios, hardening, horario
UTC del timer, rutas absolutas y que la plantilla del entorno no traiga valores secretos.
"""

import configparser
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[2]
UNIDADES = RAIZ / "deploy" / "systemd"
SERVICE = UNIDADES / "datamaq-nilm.service"
TIMER = UNIDADES / "datamaq-nilm.timer"
PLANTILLA_ENV = UNIDADES / "nilm.env.example"
CLAVES_PERMITIDAS_ENV = {"NILM_WORK_DIR", "NILM_ML_DIR", "NILM_ETIQUETA", "NILM_PYTHON", "NILM_DRY_RUN"}


class _ParserSystemd(configparser.ConfigParser):
    """configparser que conserva las mayúsculas de las claves, como exige systemd."""

    def optionxform(self, optionstr: str) -> str:
        return optionstr


def _parsear(ruta: Path) -> configparser.ConfigParser:
    parser = _ParserSystemd(strict=False, interpolation=None)
    parser.read_string(ruta.read_text(encoding="utf-8"), source=str(ruta))
    return parser


@pytest.fixture(scope="module")
def service() -> configparser.ConfigParser:
    return _parsear(SERVICE)


@pytest.fixture(scope="module")
def timer() -> configparser.ConfigParser:
    return _parsear(TIMER)


def test_service_es_oneshot_con_usuario_sin_privilegios(service: configparser.ConfigParser) -> None:
    assert service["Service"]["Type"] == "oneshot"
    assert service["Service"]["User"] == "datamaq"
    assert service["Service"]["User"] != "root"


def test_service_ejecuta_el_pipeline_con_rutas_absolutas(service: configparser.ConfigParser) -> None:
    seccion = service["Service"]
    assert seccion["ExecStart"].endswith("scripts/nilm_diario.sh")
    assert seccion["ExecStart"].startswith("/")
    assert seccion["WorkingDirectory"].startswith("/")
    assert seccion["EnvironmentFile"].startswith("/")


def test_service_trata_el_codigo_4_como_exito_con_advertencia(service: configparser.ConfigParser) -> None:
    seccion = service["Service"]
    assert "4" in seccion["SuccessExitStatus"].split()
    assert '"$EXIT_STATUS" = "4"' in seccion["ExecStopPost"]
    assert "logger -p user.warning" in seccion["ExecStopPost"]


def test_service_tiene_hardening_basico(service: configparser.ConfigParser) -> None:
    seccion = service["Service"]
    assert seccion["NoNewPrivileges"] == "yes"
    assert seccion["ProtectSystem"] == "strict"
    assert seccion["PrivateTmp"] == "yes"
    assert seccion["ProtectHome"] == "yes"
    assert seccion["ProtectKernelTunables"] == "yes"
    assert seccion["ProtectControlGroups"] == "yes"


def test_service_no_declara_instalacion_propia(service: configparser.ConfigParser) -> None:
    # El service lo activa el timer; un [Install] propio llevaría a habilitarlo a mano.
    assert not service.has_section("Install")


def test_timer_corre_0330_utc_con_persistencia_y_desfase_corto(timer: configparser.ConfigParser) -> None:
    seccion = timer["Timer"]
    assert seccion["OnCalendar"] == "*-*-* 03:30:00 UTC"
    assert seccion["Persistent"] == "true"
    assert 0 < int(seccion["RandomizedDelaySec"]) <= 300
    assert seccion["Unit"] == "datamaq-nilm.service"


def test_timer_se_instala_en_timers_target(timer: configparser.ConfigParser) -> None:
    assert timer["Install"]["WantedBy"] == "timers.target"


def test_plantilla_de_entorno_solo_tiene_claves_nilm_y_sin_valores_secretos() -> None:
    claves = set()
    for linea in PLANTILLA_ENV.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#"):
            continue
        clave = linea.partition("=")[0]
        claves.add(clave.strip())
        assert "PASSWORD" not in clave.upper() and "SECRET" not in clave.upper()
        assert "TOKEN" not in clave.upper()
    assert claves <= CLAVES_PERMITIDAS_ENV
    assert {"NILM_WORK_DIR", "NILM_ML_DIR"} <= claves
