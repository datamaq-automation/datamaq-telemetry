"""src/application/use_cases/consultar_resumen_produccion.py — Producción de una máquina: total y hoy (#547).

Todo sale del contador total del Automate vinculado; el diario del equipo no se usa. La autorización sobre la
máquina es de quien lo exponga.
"""

from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

from src.application.dtos.resumen_produccion_dto import (
    EstadoResumenProduccion,
    ProduccionHoyDTO,
    ResumenProduccionResponseDTO,
    TotalProduccionDTO,
)
from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.domain.automate.produccion import ProduccionDerivada
from src.domain.disponibilidad.entities import Maquina
from src.domain.disponibilidad.exceptions import MaquinaNoEncontradaError
from src.domain.disponibilidad.ports import RepositorioMaquinasPort
from src.domain.telemetria.ports import RepositorioDispositivosPort, RepositorioOrganizacionesPort

ZONA_PLANTA_POR_DEFECTO = "America/Argentina/Buenos_Aires"


def inicio_del_dia_local(ahora: datetime, zona: str) -> datetime:
    """Primer instante, en UTC, del día local en curso.

    Con `fold=0`: si la medianoche se repite se toma la primera, y si el cambio de horario la saltea resulta el
    instante del salto.
    """
    tz = ZoneInfo(zona)
    return datetime.combine(ahora.astimezone(tz).date(), time.min, tzinfo=tz).astimezone(timezone.utc)


class ConsultarResumenProduccionUseCase:
    def __init__(
        self,
        repo_maquinas: RepositorioMaquinasPort,
        repo_dispositivos: RepositorioDispositivosPort,
        repo_organizaciones: RepositorioOrganizacionesPort,
        produccion: CalcularProduccionAutomateUseCase,
    ) -> None:
        self.repo_maquinas = repo_maquinas
        self.repo_dispositivos = repo_dispositivos
        self.repo_organizaciones = repo_organizaciones
        self.produccion = produccion

    def ejecutar(self, maquina_id: str, ahora: datetime | None = None) -> ResumenProduccionResponseDTO:
        maquina = self.repo_maquinas.obtener_por_id(maquina_id)
        if maquina is None:
            raise MaquinaNoEncontradaError(f"Máquina '{maquina_id}' no encontrada.")
        ahora = ahora or datetime.now(timezone.utc)
        planta_id, automate_id = self._planta_y_automate(maquina)
        planta = self.repo_organizaciones.obtener_planta_por_id(planta_id) if planta_id else None
        zona = (planta.zona_horaria if planta else None) or ZONA_PLANTA_POR_DEFECTO
        desde = inicio_del_dia_local(ahora, zona)

        ultima = self.produccion.ultima_lectura(automate_id) if automate_id else None
        hoy = self.produccion.ejecutar(automate_id, desde, ahora) if automate_id else ProduccionDerivada()
        if automate_id is None:
            estado = EstadoResumenProduccion.SIN_EQUIPO
        elif ultima is None:
            estado = EstadoResumenProduccion.SIN_DATOS
        else:
            estado = EstadoResumenProduccion.OK
        leido_en = ultima.t_utc if ultima else None
        return ResumenProduccionResponseDTO(
            maquina_id=maquina.id,
            estado=estado,
            unidad=maquina.unidad_produccion,
            zona_horaria=zona,
            total=TotalProduccionDTO(unidades=ultima.valor if ultima else None, leido_en=leido_en),
            hoy=ProduccionHoyDTO(
                unidades=hoy.unidades,
                desde=desde,
                hasta=ahora,
                base_en=hoy.base.t_utc if hoy.base else None,
                lecturas=hoy.lecturas,
                reinicios=hoy.reinicios,
                retrocesos=hoy.retrocesos,
            ),
            ultima_lectura_en=leido_en,
            hora_confiable=ultima.hora_confiable if ultima else None,
        )

    def _planta_y_automate(self, maquina: Maquina) -> tuple[str | None, str | None]:
        """Planta del medidor y Automate vinculado, este último solo si sigue en la misma planta.

        Un Automate reasignado a otra planta (quizá de otra organización) deja de mostrarse.
        """
        medidor = self.repo_dispositivos.obtener_por_id(maquina.dispositivo_id)
        planta_id = medidor.planta_id if medidor else None
        if not planta_id or not maquina.automate_dispositivo_id:
            return planta_id, None
        automate = self.repo_dispositivos.obtener_por_id(maquina.automate_dispositivo_id)
        if automate is None or automate.planta_id != planta_id:
            return planta_id, None
        return planta_id, maquina.automate_dispositivo_id
