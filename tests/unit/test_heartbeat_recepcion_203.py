# tests/unit/test_heartbeat_recepcion_203.py
"""last_seen_at es monótono y usa la hora de recepción; recorded_at queda para la muestra (#203, decisión 2026-11-18)."""

from datetime import datetime, timedelta, timezone

import pytest

from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress

AHORA = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
# Umbral de inactividad del monitor de salud (monitorear_salud_dispositivos.py): 15 minutos.
UMBRAL_OFFLINE = timedelta(minutes=15)


def _dispositivo() -> Dispositivo:
    return Dispositivo(
        id="dev-203",
        device_uid=MacAddress("AABBCCDDEEFF"),
        nombre="Powermeter-EEFF",
        planta_id="planta-a",
        estado=EstadoDispositivo.ONLINE,
    )


class _RepoDispSpy:
    """Repositorio de dispositivos en memoria: registra guardar() y actualizar_heartbeat()."""

    def __init__(self, dispositivo: Dispositivo) -> None:
        self.dispositivos = {dispositivo.id: dispositivo}

    def obtener_por_uid(self, uid: MacAddress, medidor_id: int = 0) -> Dispositivo | None:
        return next((d for d in self.dispositivos.values() if d.device_uid.valor == uid.valor), None)

    def obtener_por_id(self, dispositivo_id: str) -> Dispositivo | None:
        return self.dispositivos.get(dispositivo_id)

    def guardar(self, dispositivo: Dispositivo) -> Dispositivo:
        self.dispositivos[dispositivo.id] = dispositivo
        return dispositivo

    def actualizar_heartbeat(
        self, dispositivo_id: str, estado: EstadoDispositivo, visto_por_ultima_vez, **_: object
    ) -> None:
        d = self.dispositivos.get(dispositivo_id)
        if d:
            d.estado = estado
            d.visto_por_ultima_vez = visto_por_ultima_vez


def test_muestra_vieja_despues_de_una_nueva_no_baja_last_seen_at():
    dispositivo = _dispositivo()
    nueva = AHORA
    vieja = AHORA - timedelta(hours=2)

    dispositivo.marcar_online(nueva)
    dispositivo.marcar_online(vieja)

    assert dispositivo.visto_por_ultima_vez == nueva


def test_backfill_de_dos_horas_no_marca_offline_si_la_recepcion_es_reciente():
    ResolvedorDispositivoIngesta.limpiar_cache()
    repo = _RepoDispSpy(_dispositivo())
    muestra_atrasada = AHORA - timedelta(hours=2)

    resultado = ResolvedorDispositivoIngesta.obtener_o_crear_dispositivo(
        mac_raw="AABBCCDDEEFF",
        dev_info=None,
        ahora=muestra_atrasada,
        repo_dispositivos=repo,
        hora_recepcion=AHORA,
    )

    assert resultado.estado == EstadoDispositivo.ONLINE
    # El monitor compara last_seen_at contra el reloj: con recepción reciente no lo supera el umbral.
    assert AHORA - resultado.visto_por_ultima_vez < UMBRAL_OFFLINE


def test_timestamp_de_muestra_no_entra_en_la_presencia_ni_cambia_el_estado():
    ResolvedorDispositivoIngesta.limpiar_cache()
    repo = _RepoDispSpy(_dispositivo())
    muestra_atrasada = AHORA - timedelta(hours=2)

    resultado = ResolvedorDispositivoIngesta.obtener_o_crear_dispositivo(
        mac_raw="AABBCCDDEEFF",
        dev_info=None,
        ahora=muestra_atrasada,
        repo_dispositivos=repo,
        hora_recepcion=AHORA,
    )

    # La presencia es la recepción, no la muestra; el estado sale de la presencia y no de recorded_at.
    assert resultado.visto_por_ultima_vez == AHORA
    assert resultado.visto_por_ultima_vez != muestra_atrasada
    assert resultado.estado == EstadoDispositivo.ONLINE


def test_ingesta_pasa_la_hora_de_recepcion_al_resolvedor(monkeypatch):
    capturado: dict = {}

    class _Detener(Exception):
        pass

    def _capturar(**kwargs):
        capturado.update(kwargs)
        raise _Detener()

    monkeypatch.setattr(ResolvedorDispositivoIngesta, "obtener_o_crear_dispositivo", staticmethod(_capturar))
    caso = IngestarTelemetriaUseCase.__new__(IngestarTelemetriaUseCase)
    caso.repo_dispositivos = None
    caso.permitir_auto_registro = True
    caso.logger = None
    recorded_at_iso = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()

    antes = datetime.now(timezone.utc)
    with pytest.raises(_Detener):  # cortamos tras el resolvedor: lo demás no es objeto de este test
        caso.ejecutar("telemetria/AABBCCDDEEFF/inst/v1", {"timestamp": recorded_at_iso})
    despues = datetime.now(timezone.utc)

    recepcion = capturado["hora_recepcion"]
    assert antes <= recepcion <= despues
    assert capturado["ahora"] < recepcion - timedelta(hours=1)
