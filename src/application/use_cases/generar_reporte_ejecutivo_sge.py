"""src/application/use_cases/generar_reporte_ejecutivo_sge.py — Reporte Ejecutivo ISO 50001 (#344)."""

from datetime import datetime, timezone

from src.application.dtos.reporte_ejecutivo_sge_dto import (
    ReporteEjecutivoIso50001DTO,
    ResumenPlanesAccionDTO,
)
from src.application.dtos.sge_dto import LineaBaseResponseDTO
from src.application.mappers.plan_accion_mapper import plan_accion_to_dto
from src.application.use_cases.consultar_ahorros_cusum import (
    ConsultarAhorrosCusumUseCase,
    LineaBaseNoEncontradaError,
)
from src.domain.sge.ports import RepositorioPlanesAccionSgePort
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import RepositorioOrganizacionesPort


class GenerarReporteEjecutivoIso50001UseCase:
    """Consolida EnPIs/EnB (#340), evolución CUSUM (#342) y planes PDCA (#343) para auditorías ISO 50001."""

    def __init__(
        self,
        repo_org: RepositorioOrganizacionesPort,
        repo_planes: RepositorioPlanesAccionSgePort,
    ) -> None:
        self._repo_org = repo_org
        self._repo_planes = repo_planes

    def ejecutar(
        self,
        planta_id: str,
        unidades_producidas: float | None = None,
        horas_periodo: float | None = None,
        energia_real_kwh: float | None = None,
        linea_base_id: str | None = None,
    ) -> ReporteEjecutivoIso50001DTO:
        planta = self._repo_org.obtener_planta_por_id(planta_id)
        if planta is None:
            raise PlantaNoEncontradaError(f"Planta '{planta_id}' no encontrada.")

        if unidades_producidas is None or horas_periodo is None or energia_real_kwh is None:
            faltantes = [
                nombre
                for nombre, valor in (
                    ("unidades_producidas", unidades_producidas),
                    ("horas_periodo", horas_periodo),
                    ("energia_real_kwh", energia_real_kwh),
                )
                if valor is None
            ]
            raise ValueError(
                "Faltan datos obligatorios para generar el reporte ISO 50001 / CUSUM: " + ", ".join(faltantes) + "."
            )

        lineas_raw = self._repo_org.obtener_lineas_base_planta(planta_id)
        lineas_dto = [LineaBaseResponseDTO.model_validate(lb) for lb in lineas_raw]

        ahorros_cusum = None
        if lineas_raw:
            try:
                ahorros_cusum = ConsultarAhorrosCusumUseCase(self._repo_org).ejecutar(
                    planta_id=planta_id,
                    unidades_producidas=unidades_producidas,
                    horas_periodo=horas_periodo,
                    energia_real_kwh=energia_real_kwh,
                    linea_base_id=linea_base_id,
                )
            except LineaBaseNoEncontradaError:
                ahorros_cusum = None

        planes = self._repo_planes.listar_por_planta(planta_id)
        propuestos = sum(1 for p in planes if p.estado == "PROPUESTO")
        en_ejecucion = sum(1 for p in planes if p.estado == "EN_EJECUCION")
        verificados = sum(1 for p in planes if p.estado == "VERIFICADO")
        meta_total = round(sum(p.meta_ahorro_kwh for p in planes), 2)
        verificado_total = round(sum(p.ahorro_verificado_kwh or 0.0 for p in planes), 2)

        resumen_planes = ResumenPlanesAccionDTO(
            total=len(planes),
            propuestos=propuestos,
            enEjecucion=en_ejecucion,
            verificados=verificados,
            metaAhorroTotalKwh=meta_total,
            ahorroVerificadoTotalKwh=verificado_total,
            planes=[plan_accion_to_dto(p) for p in planes],
        )

        return ReporteEjecutivoIso50001DTO(
            plantaId=planta.id,
            plantaNombre=planta.nombre,
            generadoEn=datetime.now(timezone.utc).isoformat(),
            lineasBase=lineas_dto,
            ahorrosCusum=ahorros_cusum,
            planesAccion=resumen_planes,
        )
