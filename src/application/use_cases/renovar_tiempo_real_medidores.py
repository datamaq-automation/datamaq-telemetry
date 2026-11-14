"""src/application/use_cases/renovar_tiempo_real_medidores.py — Renueva `realtime_sync_mode` según quién mira en vivo.

Ver `src/domain/telemetria/servicios/alcance_tiempo_real.py`, `limitador_rafaga.py`
y tests/unit/test_renovar_tiempo_real_medidores.py.
"""

from dataclasses import dataclass
from datetime import datetime

from src.domain.cargas.ports import ComandoRafagaPort
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.ports import RepositorioDispositivosPort
from src.domain.telemetria.servicios.alcance_tiempo_real import AlcanceTiempoReal, publico_recientemente
from src.domain.telemetria.servicios.limitador_rafaga import LimitadorRafagaService
from src.domain.telemetria.value_objects import MacAddress

SEGUNDOS_TIEMPO_REAL: int = 120


@dataclass(frozen=True)
class ResultadoRenovacionTiempoReal:
    renovados: int
    omitidos_sin_recepcion_reciente: int
    omitidos_por_tope: int = 0
    uids_limitados: tuple[str, ...] = ()


class RenovarTiempoRealMedidoresUseCase:
    def __init__(
        self,
        repo_dispositivos: RepositorioDispositivosPort,
        comando_rafaga: ComandoRafagaPort,
        limitador: LimitadorRafagaService | None = None,
    ) -> None:
        self._repo = repo_dispositivos
        self._comando = comando_rafaga
        self._limitador = limitador

    def ejecutar(self, alcance: AlcanceTiempoReal, ahora: datetime) -> ResultadoRenovacionTiempoReal:
        renovados = 0
        omitidos_reciente = 0
        omitidos_tope = 0
        uids_limitados: list[str] = []
        ahora_ts = ahora.timestamp()

        for dispositivo in self._dispositivos_del_alcance(alcance):
            if not (dispositivo.device_uid and dispositivo.device_uid.valor):
                continue
            uid = dispositivo.device_uid.valor
            if not publico_recientemente(dispositivo.visto_por_ultima_vez, ahora):
                omitidos_reciente += 1
                continue
            if self._limitador is not None and not self._limitador.puede_renovar(uid, ahora_ts):
                omitidos_tope += 1
                uids_limitados.append(uid)
                continue
            if self._comando.activar_rafaga(uid, SEGUNDOS_TIEMPO_REAL):
                if self._limitador is not None:
                    self._limitador.registrar_renovacion(uid, ahora_ts)
                renovados += 1

        return ResultadoRenovacionTiempoReal(
            renovados=renovados,
            omitidos_sin_recepcion_reciente=omitidos_reciente,
            omitidos_por_tope=omitidos_tope,
            uids_limitados=tuple(uids_limitados),
        )

    def _dispositivos_del_alcance(self, alcance: AlcanceTiempoReal) -> list[Dispositivo]:
        if alcance.vacio:
            return []
        dispositivos: list[Dispositivo] = []
        uids_pendientes = set(alcance.dispositivos)

        for uid_str in alcance.dispositivos:
            try:
                disp = self._repo.obtener_por_uid(MacAddress(uid_str))
                if disp is not None:
                    dispositivos.append(disp)
                    uids_pendientes.discard(uid_str)
            except (AttributeError, NotImplementedError, Exception):
                break

        if uids_pendientes:
            for d in self._repo.listar():
                if d.device_uid and d.device_uid.valor in uids_pendientes:
                    dispositivos.append(d)
                    uids_pendientes.discard(d.device_uid.valor)

        return dispositivos
