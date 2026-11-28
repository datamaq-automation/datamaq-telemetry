"""tests/unit/test_aislamiento_suite.py — Guardia del aislamiento de la suite respecto del entorno local (#386).

Verifica las tres barreras de `tests/conftest.py`: entorno de test fijo, `.env` ignorado y red bloqueada
fuera de los tests marcados `mysql`. Si alguna se rompe, la suite vuelve a poder escribir en la base o
conectarse al broker de la estación sin que nadie lo note.
"""

import os
import socket

import pytest
from fastapi.testclient import TestClient

from src.infrastructure.settings.config import Settings, get_settings
from tests.conftest import ConexionExternaBloqueadaError


def test_entorno_de_test_fijo_y_mqtt_apagado():
    assert os.environ["APP_ENV"] == "test"
    settings = Settings()
    assert settings.APP_ENV == "test"
    assert settings.MQTT_HABILITADO is False


def test_un_env_local_que_apunta_a_otro_host_no_cambia_la_configuracion(tmp_path):
    """Un `.env` apuntando a una base y un broker reales solo se lee si un test lo pide con `_env_file=`."""
    env_local = tmp_path / ".env"
    env_local.write_text("DB_HOST=base-real.invalid\nMQTT_BROKER_HOST=broker-real.invalid\n", encoding="utf-8")

    # Control: el archivo es válido y se leería si se pasara explícitamente.
    assert Settings(_env_file=env_local).DB_HOST == "base-real.invalid"

    # La clase ya no tiene un `.env` por omisión: la configuración no depende del `.env` de la raíz.
    assert Settings.model_config.get("env_file") is None
    settings = Settings()
    assert settings.DB_HOST != "base-real.invalid"
    assert settings.MQTT_BROKER_HOST != "broker-real.invalid"


@pytest.mark.parametrize(
    ("familia", "direccion"),
    [
        (socket.AF_INET, ("127.0.0.1", 3306)),  # MySQL local
        (socket.AF_INET, ("127.0.0.1", 8884)),  # broker MQTT local
        (socket.AF_INET6, ("::1", 3306)),
    ],
)
def test_conexion_de_red_bloqueada(familia, direccion):
    with socket.socket(familia, socket.SOCK_STREAM) as sock:
        with pytest.raises(ConexionExternaBloqueadaError):
            sock.connect(direccion)
        with pytest.raises(ConexionExternaBloqueadaError):
            sock.connect_ex(direccion)


def test_create_connection_tambien_bloqueado():
    """`socket.create_connection` es lo que usan pymysql, paho-mqtt y urllib."""
    with pytest.raises(OSError):
        socket.create_connection(("127.0.0.1", 3306), timeout=1)


def test_socket_unix_no_se_bloquea():
    """Los sockets locales de proceso (asyncio, socketpair) siguen funcionando."""
    a, b = socket.socketpair()
    with a, b:
        a.sendall(b"ok")
        assert b.recv(2) == b"ok"


def test_engine_de_la_app_no_puede_conectarse_a_mysql():
    from sqlalchemy.exc import OperationalError

    from src.infrastructure.sqlalchemy.database import get_engine

    get_engine.cache_clear()
    try:
        with pytest.raises(OperationalError) as info:
            with get_engine().connect():
                pass
        assert "bloqueada" in str(info.value)
    finally:
        get_engine.cache_clear()


def test_lifespan_de_la_app_no_arranca_mqtt(monkeypatch):
    """`TestClient(create_app())` corre el lifespan completo: no debe crear ni conectar el listener MQTT."""
    import src.infrastructure.fastapi.server as server

    creados: list[object] = []
    monkeypatch.setattr(server, "MQTTListener", lambda **kw: creados.append(kw))
    get_settings.cache_clear()

    with TestClient(server.create_app()):
        pass

    assert creados == []


def test_lifespan_de_la_app_no_intenta_conexion_tcp(monkeypatch):
    """Verifica que con APP_ENV=test el lifespan usa SQLite y no intenta ninguna conexión TCP (#411)."""
    import src.infrastructure.fastapi.server as server

    intentos_tcp: list[tuple[object, ...]] = []
    connect_original = socket.socket.connect

    def _spy_connect(self, direccion):
        if self.family in (socket.AF_INET, socket.AF_INET6):
            intentos_tcp.append(direccion)
        return connect_original(self, direccion)

    monkeypatch.setattr(socket.socket, "connect", _spy_connect)
    get_settings.cache_clear()

    with TestClient(server.create_app()):
        pass

    assert intentos_tcp == [], f"El lifespan intentó conexiones TCP: {intentos_tcp}"


def test_socket_sin_marcador_falla_con_nombre_de_marcador():
    """Un test sin marcador que intente abrir un socket falla nombrando 'mysql' o 'network' (#389)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        with pytest.raises(ConexionExternaBloqueadaError) as exc_info:
            sock.connect(("127.0.0.1", 9999))

        mensaje = str(exc_info.value)
        assert "mysql" in mensaje, f"El mensaje debe nombrar el marcador 'mysql': {mensaje}"
        assert "network" in mensaje, f"El mensaje debe nombrar el marcador 'network': {mensaje}"


def test_pymysql_sin_marcador_falla_con_nombre_de_marcador():
    """Llamar a pymysql.connect sin marcador falla nombrando el marcador requerido (#389)."""
    try:
        import pymysql
    except ImportError:
        pytest.skip("pymysql no está instalado en este entorno (#389)")

    with pytest.raises(ConexionExternaBloqueadaError) as exc_info:
        pymysql.connect(host="127.0.0.1", user="root", port=3306)

    mensaje = str(exc_info.value)
    assert "mysql" in mensaje or "network" in mensaje, f"El mensaje debe nombrar el marcador requerido: {mensaje}"


@pytest.mark.network
def test_socket_con_marcador_network_permite_red():
    """Un test marcado con `network` tiene permitido abrir conexiones (la guardia no lo rechaza) (#389)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        try:
            # Puerto cerrado localmente: debe fallar con ConnectionRefusedError del kernel, no ConexionExternaBloqueadaError
            sock.connect(("127.0.0.1", 65534))
        except ConexionExternaBloqueadaError as e:
            pytest.fail(f"La guardia de tests no debió bloquear un test marcado con `network`: {e}")
        except OSError:
            # Error de red legítimo del sistema operativo
            pass


def test_ningun_test_referencia_rutas_absolutas_fuera_del_repo():
    """Verifica que ningún test referencie rutas absolutas fuera del repo (#389)."""
    from tests.test_architecture import verify_no_absolute_external_paths_in_tests

    errores = verify_no_absolute_external_paths_in_tests()
    assert not errores, "Se encontraron referencias a rutas absolutas externas en tests:\n" + "\n".join(errores)
