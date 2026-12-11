"""tests/unit/test_realtime_command.py — Renovación de tiempo real, tope por minuto y suscripciones WS (#15, #92)."""

import asyncio
import json
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from starlette.testclient import TestClient

from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.servicios.alcance_tiempo_real import AlcanceTiempoReal, alcance_de_clientes
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.fastapi import server
from src.infrastructure.fastapi.dependencies import registrar_mqtt_listener
from src.infrastructure.fastapi.device_ownership import verificar_propiedad_dispositivo
from src.infrastructure.fastapi.renovacion_tiempo_real import INTERVALO_RENOVACION_S, marca_renovacion
from src.infrastructure.fastapi.server import (
    ConnectedClient,
    _bucle_recepcion_ws,
    _desconectar_cliente_ws,
    _registrar_cliente_ws,
    _renovar_modo_tiempo_real_medidores,
    _ws_heartbeat_loop,
    create_app,
)
from src.infrastructure.paho_mqtt.mqtt_listener import MQTTListener


def test_activar_tiempo_real_dispositivo_publica_comando():
    listener = MQTTListener.__new__(MQTTListener)
    listener._esta_conectado = True
    listener.client = MagicMock()
    listener.settings = MagicMock()

    mock_info = MagicMock()
    listener.client.publish.return_value = mock_info

    resultado = listener.activar_tiempo_real_dispositivo("D48C49005301", segundos=90)
    assert resultado is True
    listener.client.publish.assert_called_once()
    args, _ = listener.client.publish.call_args
    topico, payload_str = args
    assert topico == "m/wifi/D48C49005301/conf/com"
    assert '"set": "realtime_sync_mode"' in payload_str
    assert '"time_s": 90' in payload_str


def test_endpoint_activar_tiempo_real():
    mock_listener = MagicMock()
    mock_listener.esta_conectado.return_value = True
    mock_listener.activar_tiempo_real_dispositivo.return_value = True
    registrar_mqtt_listener(mock_listener)

    from src.infrastructure.fastapi.dependencies import (
        get_dispositivos_use_case,
        get_usuario_actual,
    )

    app = create_app()
    mock_uc = MagicMock()
    mock_disp = MagicMock()
    mock_disp.id = "disp-1"
    mock_disp.device_uid = "D48C49005301"
    mock_uc.obtener_dispositivo_de_organizacion.return_value = mock_disp

    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "user-test", "rol": "operador", "org": "org-1"}
    app.dependency_overrides[get_dispositivos_use_case] = lambda: mock_uc
    app.dependency_overrides[verificar_propiedad_dispositivo] = lambda: None

    client = TestClient(app)
    resp = client.post("/api/v1/dispositivos/disp-1/realtime?segundos=120")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert data["tiempo_real_activado"] is True
    assert data["device_uid"] == "D48C49005301"


def test_renovar_modo_tiempo_real_medidores_itera_dispositivos():
    mock_listener = MagicMock()
    mock_listener.esta_conectado.return_value = True

    mock_db = MagicMock()
    mock_repo = MagicMock()
    mock_disp = Dispositivo(
        id="d1",
        device_uid=MacAddress("AABBCCDDEEFF"),
        nombre="d1",
        visto_por_ultima_vez=datetime.now(timezone.utc),
    )
    mock_repo.obtener_por_uid.return_value = mock_disp

    with (
        patch("src.infrastructure.fastapi.renovacion_tiempo_real.get_session_factory", return_value=lambda: mock_db),
        patch("src.infrastructure.fastapi.renovacion_tiempo_real.MySQLDispositivosRepository", return_value=mock_repo),
    ):
        _renovar_modo_tiempo_real_medidores(mock_listener, [_cliente(suscripciones={"AABBCCDDEEFF"})])

        mock_listener.activar_tiempo_real_dispositivo.assert_called_once_with("AABBCCDDEEFF", segundos=120)


def test_renovar_con_cliente_renueva_solo_suscriptos():
    mock_listener = MagicMock()
    mock_listener.esta_conectado.return_value = True
    mock_repo = MagicMock()
    mock_repo.obtener_por_uid.return_value = None
    with (
        patch(
            "src.infrastructure.fastapi.renovacion_tiempo_real.get_session_factory", return_value=lambda: MagicMock()
        ),
        patch("src.infrastructure.fastapi.renovacion_tiempo_real.MySQLDispositivosRepository", return_value=mock_repo),
    ):
        _renovar_modo_tiempo_real_medidores(mock_listener, [_cliente(suscripciones={"AABBCCDDEEFF"})])
    mock_repo.obtener_por_uid.assert_called_once()


def test_renovar_sin_alcance_no_abre_sesion():
    with patch("src.infrastructure.fastapi.renovacion_tiempo_real.get_session_factory") as factory:
        _renovar_modo_tiempo_real_medidores(MagicMock(), [_cliente(suscripciones=set())])
    factory.assert_not_called()


@pytest.fixture(autouse=True)
def _marca_limpia():
    """La marca es estado de módulo: cada test arranca sin renovación previa."""
    marca_renovacion.ultima = 0.0
    yield
    marca_renovacion.ultima = 0.0


def _cliente(
    org: str | None = None,
    es_superadmin: bool = False,
    suscripciones: set[str] | None = None,
) -> ConnectedClient:
    subs = suscripciones if suscripciones is not None else ({f"UID_{org}"} if org else set())
    return ConnectedClient(
        websocket=MagicMock(),
        organizacion_id=org,
        es_superadmin=es_superadmin,
        suscripciones=subs,
    )


@pytest.fixture
def renovaciones():
    """Clientes con los que se pidió renovar al conectar uno nuevo; aísla `active_websockets`."""
    llamadas: list[list[ConnectedClient]] = []
    listener = MagicMock()
    listener.esta_conectado.return_value = True
    server.active_websockets.clear()
    with (
        patch("src.infrastructure.fastapi.server.get_mqtt_listener", return_value=listener),
        patch(
            "src.infrastructure.fastapi.server._renovar_modo_tiempo_real_medidores",
            side_effect=lambda _l, clientes, **_kw: llamadas.append(clientes),
        ),
    ):
        yield llamadas
    server.active_websockets.clear()


def test_primer_cliente_renueva_su_alcance(renovaciones):
    cliente = _cliente(org="org-a")
    _registrar_cliente_ws(cliente, "h")
    assert renovaciones == [[cliente]]


def test_cliente_de_una_organizacion_ya_cubierta_no_renueva(renovaciones):
    _registrar_cliente_ws(_cliente(org="org-a"), "h")
    _registrar_cliente_ws(_cliente(org="org-a"), "h")
    assert len(renovaciones) == 1


def test_cliente_de_otra_organizacion_renueva_sin_esperar_al_heartbeat(renovaciones):
    _registrar_cliente_ws(_cliente(org="org-a"), "h")
    nuevo = _cliente(org="org-b")
    _registrar_cliente_ws(nuevo, "h")
    assert renovaciones[-1] == [nuevo]
    assert len(renovaciones) == 2


def test_con_superadmin_conectado_otro_cliente_no_renueva_si_ya_esta_cubierto(renovaciones):
    superadmin = _cliente(es_superadmin=True, suscripciones={"UID_org-a", "UID_org-b"})
    _registrar_cliente_ws(superadmin, "h")
    _registrar_cliente_ws(_cliente(org="org-b", suscripciones={"UID_org-b"}), "h")
    assert len(renovaciones) == 1


def test_superadmin_que_llega_despues_renueva(renovaciones):
    _registrar_cliente_ws(_cliente(org="org-a"), "h")
    superadmin = _cliente(es_superadmin=True, suscripciones={"UID_super"})
    _registrar_cliente_ws(superadmin, "h")
    assert renovaciones[-1] == [superadmin]


def test_heartbeat_loguea_el_error_en_vez_de_tragarlo():
    server.active_websockets.clear()
    cliente = ConnectedClient(websocket=AsyncMock(), organizacion_id="org-a", es_superadmin=False)
    server.active_websockets.append(cliente)
    esperas = iter([None, asyncio.CancelledError()])

    async def _sleep(_s: float) -> None:
        resultado = next(esperas)
        if resultado is not None:
            raise resultado

    try:
        with (
            patch("src.infrastructure.fastapi.server.asyncio.sleep", side_effect=_sleep),
            patch("src.infrastructure.fastapi.server.get_mqtt_listener", side_effect=RuntimeError("broker caido")),
            patch("src.infrastructure.fastapi.server.logger") as logger,
        ):
            asyncio.run(_ws_heartbeat_loop())
    finally:
        server.active_websockets.clear()
    logger.warning.assert_called_once_with("ws_heartbeat_fallido", error="broker caido")


def _un_tick_de_heartbeat() -> None:
    """Corre una vuelta de `_ws_heartbeat_loop` sin esperar los 25 s."""
    esperas = iter([None, asyncio.CancelledError()])

    async def _sleep(_s: float) -> None:
        resultado = next(esperas)
        if resultado is not None:
            raise resultado

    with patch("src.infrastructure.fastapi.server.asyncio.sleep", side_effect=_sleep):
        asyncio.run(_ws_heartbeat_loop())


def _con_websocket_async(cliente: ConnectedClient) -> ConnectedClient:
    cliente.websocket = AsyncMock()
    return cliente


def test_primer_tick_del_heartbeat_no_repite_la_renovacion_de_la_conexion(renovaciones):
    """#15: al conectarse se veían dos realtime_mode_auto_renovado separados por 1,4 s."""
    _registrar_cliente_ws(_con_websocket_async(_cliente(org="org-a")), "h")
    _un_tick_de_heartbeat()
    assert len(renovaciones) == 1


def test_heartbeat_renueva_cuando_vence_la_marca(renovaciones):
    _registrar_cliente_ws(_con_websocket_async(_cliente(org="org-a")), "h")
    marca_renovacion.ultima -= INTERVALO_RENOVACION_S
    _un_tick_de_heartbeat()
    assert len(renovaciones) == 2


def test_cliente_de_otra_organizacion_no_corre_la_marca_de_las_ya_conectadas(renovaciones):
    """Correrla dejaría a org-a sin renovar más de 120 s: el medidor volvería a 5 min."""
    _registrar_cliente_ws(_con_websocket_async(_cliente(org="org-a")), "h")
    marca_previa = marca_renovacion.ultima
    _registrar_cliente_ws(_con_websocket_async(_cliente(org="org-b")), "h")
    assert len(renovaciones) == 2
    assert marca_renovacion.ultima == marca_previa


def test_superadmin_que_llega_despues_corre_la_marca(renovaciones):
    _registrar_cliente_ws(_con_websocket_async(_cliente(org="org-a")), "h")
    marca_renovacion.ultima = 0.0
    _registrar_cliente_ws(_con_websocket_async(_cliente(suscripciones={"UID_org-a", "UID_extra"})), "h")
    assert marca_renovacion.ultima > 0.0


# --- Tests de Infraestructura WS (#92 specs/rafaga-por-cliente-y-tope.md §6) ---


@pytest.mark.asyncio
async def test_subscribe_entrante_actualiza_alcance():
    """Mensaje subscribe entrante actualiza el alcance de la conexión (specs/rafaga-por-cliente-y-tope.md §6)."""
    server.active_websockets.clear()
    ws = AsyncMock()
    ws.receive_text.side_effect = [
        json.dumps({"action": "subscribe", "device_uid": "ECC9FF005306"}),
        asyncio.CancelledError(),
    ]
    cliente = ConnectedClient(websocket=ws, organizacion_id="org-a", es_superadmin=False)
    server.active_websockets.append(cliente)

    try:
        await _bucle_recepcion_ws(ws, cliente)
    except asyncio.CancelledError:
        pass

    assert "ECC9FF005306" in cliente.suscripciones
    alcance = alcance_de_clientes(server.active_websockets)
    assert "ECC9FF005306" in alcance.dispositivos
    server.active_websockets.clear()


def test_cliente_que_cierra_quita_alcance():
    """Desconexión saca el equipo del alcance (specs/rafaga-por-cliente-y-tope.md §6)."""
    server.active_websockets.clear()
    ws = AsyncMock()
    cliente = ConnectedClient(
        websocket=ws,
        organizacion_id="org-a",
        es_superadmin=False,
        suscripciones={"ECC9FF005306"},
    )
    _registrar_cliente_ws(cliente, "127.0.0.1")
    assert "ECC9FF005306" in alcance_de_clientes(server.active_websockets).dispositivos

    _desconectar_cliente_ws(cliente, "127.0.0.1", "ws_cliente_desconectado")
    assert "ECC9FF005306" not in alcance_de_clientes(server.active_websockets).dispositivos
    server.active_websockets.clear()


def test_log_de_renovacion_limitada():
    """El log realtime_renovacion_limitada se emite con UID y motivo al superar el tope (#92)."""
    from src.infrastructure.fastapi.renovacion_tiempo_real import limitador_rafaga, renovar_modo_tiempo_real_medidores

    limitador_rafaga.limpiar()
    listener = MagicMock()
    listener.activar_tiempo_real_dispositivo.return_value = True

    alcance = AlcanceTiempoReal(dispositivos=frozenset({"ECC9FF005306"}))
    mock_db = MagicMock()
    disp = Dispositivo(
        id="d1",
        device_uid=MacAddress("ECC9FF005306"),
        nombre="d1",
        visto_por_ultima_vez=datetime.now(timezone.utc),
    )
    mock_repo = MagicMock()
    mock_repo.obtener_por_uid.return_value = disp

    with (
        patch("src.infrastructure.fastapi.renovacion_tiempo_real.get_session_factory") as factory,
        patch("src.infrastructure.fastapi.renovacion_tiempo_real.MySQLDispositivosRepository", return_value=mock_repo),
        patch("src.infrastructure.fastapi.renovacion_tiempo_real.logger") as logger,
    ):
        factory.return_value = lambda: mock_db
        # Renovar 1 (pasa)
        renovar_modo_tiempo_real_medidores(listener, alcance, motivo="suscripcion")
        # Renovar 2 (pasa)
        renovar_modo_tiempo_real_medidores(listener, alcance, motivo="suscripcion")
        # Renovar 3 (supera tope N=2 -> limitada)
        renovar_modo_tiempo_real_medidores(listener, alcance, motivo="suscripcion")

    llamadas_limitadas = [call for call in logger.info.call_args_list if call[0][0] == "realtime_renovacion_limitada"]
    assert len(llamadas_limitadas) >= 1
    _, kwargs = llamadas_limitadas[0]
    assert kwargs.get("uid") == "ECC9FF005306"
    assert kwargs.get("motivo") == "suscripcion"
