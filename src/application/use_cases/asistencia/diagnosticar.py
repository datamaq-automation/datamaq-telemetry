"""src/application/use_cases/asistencia/diagnosticar.py — Diagnóstico de asistencia técnica (#321)."""

from collections.abc import Callable
from datetime import datetime, timezone

from src.domain.asistencia.entities import Diagnostico, EvidenciaEquipo
from src.domain.asistencia.exceptions import EquipoNoEncontradoError
from src.domain.asistencia.services import DiagnosticadorAsistencia
from src.domain.asistencia.value_objects import MotivoAsistencia
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.ports import RepositorioDispositivosPort, RepositorioTelemetriaPort


def _ahora_utc() -> datetime:
    return datetime.now(timezone.utc)


class DiagnosticarUseCase:
    """Solo lee. Quien llama ya comprobó que el usuario puede ver la planta."""

    def __init__(
        self,
        repo_dispositivos: RepositorioDispositivosPort,
        repo_telemetria: RepositorioTelemetriaPort,
        diagnosticador: DiagnosticadorAsistencia,
        reloj: Callable[[], datetime] = _ahora_utc,
    ) -> None:
        self._repo_dispositivos = repo_dispositivos
        self._repo_telemetria = repo_telemetria
        self._diagnosticador = diagnosticador
        self._reloj = reloj

    def ejecutar(self, planta_id: str, motivo: MotivoAsistencia, dispositivo_id: str | None = None) -> Diagnostico:
        equipos = self._equipos(planta_id, dispositivo_id)
        evidencia = self._reunir_evidencia(equipos, motivo) if motivo.revisa_equipos else []
        return self._diagnosticador.evaluar(motivo, evidencia, self._reloj())

    def _equipos(self, planta_id: str, dispositivo_id: str | None) -> list[Dispositivo]:
        if dispositivo_id is None:
            return self._repo_dispositivos.listar(planta_id=planta_id)
        equipo = self._repo_dispositivos.obtener_por_id(dispositivo_id)
        if equipo is None or equipo.planta_id != planta_id:
            raise EquipoNoEncontradoError(dispositivo_id)
        return [equipo]

    def _reunir_evidencia(self, equipos: list[Dispositivo], motivo: MotivoAsistencia) -> list[EvidenciaEquipo]:
        lecturas = self._repo_telemetria.obtener_ultimas_instantaneas_por_dispositivos([e.id for e in equipos])
        con_alertas = motivo is MotivoAsistencia.ALARMA
        return [
            EvidenciaEquipo(
                dispositivo=equipo,
                ultima_lectura=lecturas.get(equipo.id),
                alertas_abiertas=tuple(self._repo_telemetria.listar_alertas(equipo.id, solo_abiertas=True))
                if con_alertas
                else (),
            )
            for equipo in equipos
        ]
