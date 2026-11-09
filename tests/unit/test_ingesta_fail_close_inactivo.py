"""tests/unit/test_ingesta_fail_close_inactivo.py — Fail-close de ingesta MQTT ante dispositivo/planta suspendida (#181)."""

from typing import Any

import pytest

from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress

TOPICO = "m/wifi/AABBCCDDEEFF/inst"
PAYLOAD: dict[str, Any] = {"timestamp": "2026-11-09T12:00:00Z", "total": {"net_active_power_W": 1000.0}}


class _RepoTelem:
    def __init__(self) -> None:
        self.instantaneas: list[object] = []
        self.alertas: list[object] = []

    def guardar_instantanea(self, lectura: object) -> None:
        self.instantaneas.append(lectura)

    def guardar_alerta(self, alerta: object) -> None:
        self.alertas.append(alerta)

    def listar_alertas(self, **kwargs: Any) -> list[object]:
        return []

    def __getattr__(self, nombre: str) -> Any:
        return lambda *a, **k: None


class _RepoDisp:
    def __init__(self, esta_activo: bool) -> None:
        self.dispositivo = Dispositivo(
            id="dev-1",
            device_uid=MacAddress("AABBCCDDEEFF"),
            nombre="PM",
            estado=EstadoDispositivo.ONLINE,
            esta_activo=esta_activo,
        )

    def obtener_por_uid(self, uid: MacAddress, medidor_id: int = 0) -> Dispositivo | None:
        return self.dispositivo

    def obtener_por_id(self, dispositivo_id: str) -> Dispositivo | None:
        return self.dispositivo

    def guardar(self, dispositivo: Dispositivo) -> Dispositivo:
        return dispositivo

    def __getattr__(self, nombre: str) -> Any:
        return lambda *a, **k: None


class _Publicador:
    def __init__(self) -> None:
        self.publicados: list[tuple[str, Any]] = []

    def publicar_telemetria_en_vivo(self, topico: str, payload: Any) -> None:
        self.publicados.append((topico, payload))


class _Logger:
    def __init__(self) -> None:
        self.infos: list[tuple[str, dict[str, Any]]] = []

    def info(self, evento: str, **kw: Any) -> None:
        self.infos.append((evento, kw))

    def __getattr__(self, nombre: str) -> Any:
        return lambda *a, **k: None


@pytest.fixture(autouse=True)
def _limpiar_cache():
    ResolvedorDispositivoIngesta._device_cache.clear()
    yield
    ResolvedorDispositivoIngesta._device_cache.clear()


def _caso(esta_activo: bool):
    repo_t, repo_d, pub, log = _RepoTelem(), _RepoDisp(esta_activo), _Publicador(), _Logger()
    uc = IngestarTelemetriaUseCase(
        repo_dispositivos=repo_d, repo_telemetria=repo_t, publicador=pub, logger=log, permitir_auto_registro=False
    )
    return uc, repo_t, pub, log


def test_dispositivo_suspendido_se_descarta_sin_persistir_ni_emitir_websocket():
    uc, repo_t, pub, log = _caso(esta_activo=False)

    uc.ejecutar(TOPICO, dict(PAYLOAD))

    assert repo_t.instantaneas == []
    assert repo_t.alertas == []
    assert pub.publicados == []
    eventos = [e for e, _ in log.infos]
    assert "telemetria_descartada_entidad_suspendida" in eventos


def test_log_de_descarte_es_info_y_lleva_el_mensaje_de_negocio():
    uc, _, _, log = _caso(esta_activo=False)

    uc.ejecutar(TOPICO, dict(PAYLOAD))

    (_, datos) = next(i for i in log.infos if i[0] == "telemetria_descartada_entidad_suspendida")
    assert datos["dispositivo_id"] == "dev-1"
    assert datos["mensaje"] == "Telemetría descartada: planta o entidad suspendida"


def test_dispositivo_activo_sigue_publicando_en_vivo():
    uc, _, pub, log = _caso(esta_activo=True)

    uc.ejecutar(TOPICO, dict(PAYLOAD))

    assert pub.publicados, "un dispositivo activo debe seguir emitiendo en vivo"
    assert "telemetria_descartada_entidad_suspendida" not in [e for e, _ in log.infos]


def test_procesar_con_dispositivo_suspendido_descarta_y_loguea():
    uc, repo_t, _, log = _caso(esta_activo=False)
    from datetime import datetime, timezone

    disp = Dispositivo(
        id="dev-inactivo",
        device_uid=MacAddress("AABBCCDDEEFF"),
        nombre="PM Inactivo",
        estado=EstadoDispositivo.OFFLINE,
        esta_activo=False,
    )
    uc.procesar_con_dispositivo(TOPICO, "AABBCCDDEEFF", "inst", dict(PAYLOAD), disp, datetime.now(timezone.utc))

    assert repo_t.instantaneas == []
    assert any(
        e == "telemetria_descartada_entidad_suspendida" and d["dispositivo_id"] == "dev-inactivo" for e, d in log.infos
    )


def test_dispositivo_suspendido_en_subtopico_acc_no_emite_ws():
    uc, _, pub, log = _caso(esta_activo=False)

    uc.ejecutar("m/wifi/AABBCCDDEEFF/acc", {"timestamp": "2026-11-09T12:00:00Z", "energy": 123.4})

    assert pub.publicados == []
    assert any(e == "telemetria_descartada_entidad_suspendida" for e, _ in log.infos)
