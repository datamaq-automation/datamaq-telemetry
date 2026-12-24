"""tests/conftest.py — Aislamiento de la suite respecto del entorno local (#386).

Cuatro barreras, en este orden:

0. Sin las variables GIT_* que exporta un hook (#413): con GIT_DIR heredado, el `git init/config/commit` de un
   test escribe en el repo real (core.bare, identidad de prueba, commits y tags espurios) y no en su temporal.

1. Entorno de test fijo, antes de importar `src`: `APP_ENV=test` y `MQTT_HABILITADO=false`. Así ningún
   `TestClient(create_app())` arranca el listener MQTT contra el broker del `.env` o de la estación.
2. `Settings` deja de leer el `.env` de la raíz: un `.env` local (que puede apuntar a una base real) no
   cambia lo que ve un test. Un test que necesite un archivo de entorno lo pasa con `_env_file=`.
3. Toda conexión TCP/UDP (IPv4 o IPv6) falla al instante con `ConexionExternaBloqueadaError`, salvo en
   los tests marcados `mysql` (base `datamaq_ci`, decisión 2026-11-27). Cubre MySQL, MQTT y HTTP: el
   lifespan y los repositorios no pueden tocar la base ni el broker locales aunque lo intenten.
"""

import os
import signal
import socket
import sys

# 1. Entorno de test: antes de cualquier import de `src` (Settings se lee al importar varios módulos).
os.environ["APP_ENV"] = "test"
os.environ["MQTT_HABILITADO"] = "false"
# Asegura que DEFAULT_USER_PASSWORD esté disponible para tests que inicializan Settings sin env específico
os.environ.setdefault("DEFAULT_USER_PASSWORD", "test-default-user-password-seguro")

import pytest

from scripts.verificar_politica_pr import VARIABLES_GIT_DE_HOOK
from src.infrastructure.settings.config import Settings, get_settings

# 0. Git aislado: antes de cualquier test que invoque git.
for _variable in VARIABLES_GIT_DE_HOOK:
    os.environ.pop(_variable, None)

# 2. Sin `.env`: pydantic-settings lee `model_config["env_file"]` en cada instanciación.
Settings.model_config["env_file"] = None
get_settings.cache_clear()

# `models` y sus módulos hijos se importan entre sí: solo cargan bien si `models` va primero. Sin esto, un archivo de test
# que importe antes un hijo falla o pasa según el orden, y el orden cambia al repartir la suite en partes.
import src.infrastructure.sqlalchemy.models  # noqa: E402, F401


# 3. Red bloqueada fuera de los tests marcados `mysql`.
class ConexionExternaBloqueadaError(ConnectionRefusedError):
    """Un test intentó abrir una conexión de red: la suite no toca bases, brokers ni servicios reales."""


_FAMILIAS_DE_RED = {socket.AF_INET, socket.AF_INET6}
_conectar_original = socket.socket.connect
_conectar_ex_original = socket.socket.connect_ex
_red_permitida = False


def _rechazar_si_es_red(sock, direccion):
    if not _red_permitida and sock.family in _FAMILIAS_DE_RED:
        raise ConexionExternaBloqueadaError(
            f"Conexión de red bloqueada en tests: {direccion!r}. Solo los tests marcados `mysql` o `network` pueden "
            "abrir conexiones (ver tests/conftest.py, #389)."
        )


def _conectar_bloqueado(self, direccion):
    _rechazar_si_es_red(self, direccion)
    return _conectar_original(self, direccion)


def _conectar_ex_bloqueado(self, direccion):
    _rechazar_si_es_red(self, direccion)
    return _conectar_ex_original(self, direccion)


socket.socket.connect = _conectar_bloqueado
socket.socket.connect_ex = _conectar_ex_bloqueado

try:
    import pymysql
    import pymysql.err

    class PyMySQLConexionBloqueadaError(pymysql.err.OperationalError, ConexionExternaBloqueadaError):
        """Error de conexión a MySQL bloqueada compatible con pymysql y ConexionExternaBloqueadaError (#389)."""

    _pymysql_connect_original = pymysql.connect

    def _pymysql_connect_bloqueado(*args, **kwargs):
        if not _red_permitida:
            raise PyMySQLConexionBloqueadaError(
                2003,
                "Conexión a MySQL con pymysql bloqueada en tests. Solo los tests marcados `mysql` o `network` pueden "
                "abrir conexiones (ver tests/conftest.py, #389).",
            )
        return _pymysql_connect_original(*args, **kwargs)

    pymysql.connect = _pymysql_connect_bloqueado
except ImportError:
    pass


@pytest.fixture(autouse=True)
def _red_solo_para_tests_marcados(request):
    global _red_permitida
    _red_permitida = (
        request.node.get_closest_marker("mysql") is not None or request.node.get_closest_marker("network") is not None
    )
    yield
    _red_permitida = False


@pytest.fixture(autouse=True)
def _aislar_estado_de_clase_ingesta():
    """Caches de clase de la ingesta (dispositivos resueltos, heartbeats, throttle, persistencia de alertas).

    En producción hay un solo proceso MQTT; en tests, con pytest-xdist, el orden por worker cambia y un test
    heredaba el estado de otro. Se limpia antes de cada test de toda la suite, no solo de `tests/unit/`.
    """
    from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
    from src.infrastructure.fastapi.headers_historico import cache_potencia_referencia

    IngestarTelemetriaUseCase.limpiar_estado()
    cache_potencia_referencia.limpiar()
    yield


@pytest.fixture(autouse=True)
def _aislar_singletons_con_estado_de_dependencias():
    """Rate limiter y revocación de tokens guardan estado en memoria y viven en una caché de función.

    Sin este reset, un test que registra intentos fallidos o revoca un token afecta a los siguientes.
    """
    from src.infrastructure.fastapi.dependencies import get_rate_limiter, get_token_revocation_service

    get_rate_limiter.cache_clear()
    get_token_revocation_service.cache_clear()
    yield
    get_rate_limiter.cache_clear()
    get_token_revocation_service.cache_clear()


@pytest.fixture(autouse=True)
def _aislar_active_websockets_global():
    """Garantiza que active_websockets no contamine tests subsiguientes en el mismo worker de xdist (#288).

    Solo actúa si server.py ya fue importado en el worker, evitando la sobrecarga
    de importación en suites que no usan FastAPI.
    """
    yield
    server_mod = sys.modules.get("src.infrastructure.fastapi.server")
    if server_mod is not None:
        active = getattr(server_mod, "active_websockets", None)
        if active:
            active.clear()


# 4. Timeout de seguridad por test (#380 / GAU-3).
# Por defecto 120 segundos (configurable vía env PYTEST_TIMEOUT_DEFAULT).
# Un test puntual puede ajustar o eximirse con @pytest.mark.timeout(segundos).
_DEFAULT_TEST_TIMEOUT_S = int(os.environ.get("PYTEST_TIMEOUT_DEFAULT", "120"))


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item):
    """Interrumpe la ejecución del test si supera el timeout de seguridad (#380)."""
    sigalrm = getattr(signal, "SIGALRM", None)
    if sigalrm is None:
        yield
        return

    marker = item.get_closest_marker("timeout")
    if marker and marker.args:
        timeout_s = int(marker.args[0])
    else:
        timeout_s = _DEFAULT_TEST_TIMEOUT_S

    if timeout_s <= 0:
        yield
        return

    def _manejador_timeout(signum, frame):
        raise TimeoutError(f"Test excedió el timeout de seguridad de {timeout_s}s (#380)")

    prev_handler = signal.signal(sigalrm, _manejador_timeout)
    signal.alarm(timeout_s)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(sigalrm, prev_handler)
