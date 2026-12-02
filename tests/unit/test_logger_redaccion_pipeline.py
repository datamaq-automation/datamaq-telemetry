"""tests/unit/test_logger_redaccion_pipeline.py — El pipeline REAL de logging no filtra secretos (#471, SGSI-6).

`SanitizingLoggingFilter` (#348) solo se probaba de forma aislada: nadie lo instalaba en
`setup_logging()`. Estos tests configuran el pipeline de producción y miran lo que sale por stdout.
"""

import json
import logging

import pytest
import structlog

from src.infrastructure.settings.config import get_settings
from src.infrastructure.settings.logger import get_logger, setup_logging

SECRETO = "SuperSecreta123"


@pytest.fixture(autouse=True)
def _restaurar_root_logger():
    """Igual que en test_logger_setup.py: setup_logging() reemplaza los handlers del root logger."""
    root_logger = logging.getLogger()
    handlers_originales = root_logger.handlers[:]
    nivel_original = root_logger.level
    yield
    root_logger.handlers[:] = handlers_originales
    root_logger.setLevel(nivel_original)
    structlog.reset_defaults()


@pytest.fixture(params=["json", "console"])
def salida(monkeypatch, capsys, request):
    """Devuelve `leer()`, que configura el pipeline con el formato pedido y devuelve lo emitido.

    La configuración se hace al llamar a `leer()` (dentro del cuerpo del test) y no al armar la
    fixture: `setup_logging()` congela `sys.stdout`, y `capsys` cambia de captura entre la fase de
    preparación y la de ejecución. Configurar antes dejaba la salida vacía y los tests de ausencia
    de secretos pasaban por vacío.
    """
    monkeypatch.setenv("LOG_FORMAT", request.param)
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    get_settings.cache_clear()
    yield _Salida(capsys)
    get_settings.cache_clear()


class _Salida:
    def __init__(self, capsys):
        self._capsys = capsys

    def iniciar(self) -> None:
        setup_logging()

    def __call__(self) -> str:
        texto = self._capsys.readouterr().out
        assert texto.strip(), "el pipeline no emitió nada: el test no puede probar la ausencia de secretos"
        return texto


def test_secreto_en_el_texto_del_evento_no_sale(salida):
    salida.iniciar()
    get_logger("probe").error(f"falla de conexion password={SECRETO}")

    assert SECRETO not in salida()


def test_secreto_dentro_del_traceback_no_sale(salida):
    salida.iniciar()
    try:
        raise RuntimeError(f"no conecta a mysql://admin:{SECRETO}@10.0.0.5/db password={SECRETO}")
    except RuntimeError:
        structlog.get_logger("probe").error("con traceback", exc_info=True)

    texto = salida()
    assert SECRETO not in texto
    assert "RuntimeError" in texto  # el traceback sigue siendo útil para diagnosticar


def test_secreto_en_log_de_libreria_externa_no_sale(salida):
    salida.iniciar()
    logging.getLogger("terceros").error(f"fallo de la libreria token={SECRETO}")

    assert SECRETO not in salida()


def test_secreto_en_log_stdlib_con_exc_info_no_sale(salida):
    salida.iniciar()
    try:
        raise ValueError(f"credencial invalida secret={SECRETO}")
    except ValueError:
        logging.getLogger("terceros").exception("fallo")

    assert SECRETO not in salida()


def test_campo_con_nombre_sensible_sigue_redactado(salida):
    salida.iniciar()
    get_logger("probe").error("evento con campo", password=SECRETO)

    assert SECRETO not in salida()


def test_un_mensaje_normal_no_se_altera(salida):
    salida.iniciar()
    get_logger("probe").info("medidor_conectado", dispositivo="EC:C9:FF:B5:7F:20", potencia_kw=12.5)

    texto = salida()
    assert "medidor_conectado" in texto
    assert "EC:C9:FF:B5:7F:20" in texto
    assert "12.5" in texto


def test_json_sigue_siendo_json_valido_tras_redactar(monkeypatch, capsys):
    monkeypatch.setenv("LOG_FORMAT", "json")
    get_settings.cache_clear()
    setup_logging()
    try:
        raise RuntimeError(f"clave password={SECRETO}")
    except RuntimeError:
        structlog.get_logger("probe").error(f"falla password={SECRETO}", exc_info=True)

    registro = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert SECRETO not in json.dumps(registro)
    assert registro["level"] == "error"
    assert "RuntimeError" in registro["exception"]
    get_settings.cache_clear()
