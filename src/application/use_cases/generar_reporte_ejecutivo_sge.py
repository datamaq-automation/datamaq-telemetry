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
from src.application.use_cases.recolector_datos_iso50001 import (
    calcular_enpi,
    recolectar_datos_periodo_iso,
    resolver_contexto_tarifario,
)
from src.domain.automate.ports import RepositorioProduccionAutomatePort
from src.domain.sge.ports import RepositorioPlanesAccionSgePort
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)


class GenerarReporteEjecutivoIso50001UseCase:
    """Consolida EnPIs/EnB (#340), evolución CUSUM (#342) y planes PDCA (#343) para auditorías ISO 50001."""

    def __init__(
        self,
        repo_org: RepositorioOrganizacionesPort,
        repo_planes: RepositorioPlanesAccionSgePort,
        repo_telemetria: RepositorioTelemetriaPort | None = None,
        repo_dispositivos: RepositorioDispositivosPort | None = None,
        repo_produccion_automate: RepositorioProduccionAutomatePort | None = None,
    ) -> None:
        self._repo_org = repo_org
        self._repo_planes = repo_planes
        self._repo_telemetria = repo_telemetria
        self._repo_dispositivos = repo_dispositivos
        self._repo_produccion_automate = repo_produccion_automate

    def ejecutar(
        self,
        planta_id: str,
        unidades_producidas: float | None = None,
        horas_periodo: float | None = None,
        energia_real_kwh: float | None = None,
        linea_base_id: str | None = None,
        desde: datetime | None = None,
        hasta: datetime | None = None,
    ) -> ReporteEjecutivoIso50001DTO:
        planta = self._repo_org.obtener_planta_por_id(planta_id)
        if planta is None:
            raise PlantaNoEncontradaError(f"Planta '{planta_id}' no encontrada.")

        ctx_tarifa = resolver_contexto_tarifario(self._repo_org, planta_id)
        lineas_raw = self._repo_org.obtener_lineas_base_planta(planta_id)
        lineas_dto = [LineaBaseResponseDTO.model_validate(lb) for lb in lineas_raw]

        ahorros_cusum = None
        if lineas_raw:
            try:
                ahorros_cusum = ConsultarAhorrosCusumUseCase(
                    self._repo_org,
                    repo_telemetria=self._repo_telemetria,
                    repo_dispositivos=self._repo_dispositivos,
                    repo_produccion_automate=self._repo_produccion_automate,
                ).ejecutar(
                    planta_id=planta_id,
                    unidades_producidas=unidades_producidas,
                    horas_periodo=horas_periodo,
                    energia_real_kwh=energia_real_kwh,
                    linea_base_id=linea_base_id,
                    desde=desde,
                    hasta=hasta,
                )
            except LineaBaseNoEncontradaError:
                ahorros_cusum = None

        if ahorros_cusum is not None:
            enpi_tipo = ahorros_cusum.enpi_tipo
            enpi_valor = ahorros_cusum.enpi_valor
            enpi_unidad = ahorros_cusum.enpi_unidad
            huecos = list(ahorros_cusum.huecos)
        else:
            datos = recolectar_datos_periodo_iso(
                repo_org=self._repo_org,
                planta_id=planta_id,
                repo_telemetria=self._repo_telemetria,
                repo_dispositivos=self._repo_dispositivos,
                repo_produccion_automate=self._repo_produccion_automate,
                desde=desde,
                hasta=hasta,
                horas_periodo=horas_periodo,
                energia_real_kwh=energia_real_kwh,
                unidades_producidas=unidades_producidas,
            )
            enpi_tipo, enpi_valor, enpi_unidad = calcular_enpi(datos.energia_real_kwh, datos.unidades_producidas)
            huecos = datos.huecos

        return ReporteEjecutivoIso50001DTO(
            plantaId=planta.id,
            plantaNombre=planta.nombre,
            generadoEn=datetime.now(timezone.utc).isoformat(),
            lineasBase=lineas_dto,
            ahorrosCusum=ahorros_cusum,
            planesAccion=self._resumen_planes(planta_id),
            enpiTipo=enpi_tipo,
            enpiValor=enpi_valor,
            enpiUnidad=enpi_unidad,
            huecos=huecos,
            distribuidora=ctx_tarifa.distribuidora,
            tarifa=ctx_tarifa.tarifa,
            detalleTarifa=ctx_tarifa.detalle_tarifa,
        )

    def _resumen_planes(self, planta_id: str) -> ResumenPlanesAccionDTO:
        planes = self._repo_planes.listar_por_planta(planta_id)
        return ResumenPlanesAccionDTO(
            total=len(planes),
            propuestos=sum(1 for p in planes if p.estado == "PROPUESTO"),
            enEjecucion=sum(1 for p in planes if p.estado == "EN_EJECUCION"),
            verificados=sum(1 for p in planes if p.estado == "VERIFICADO"),
            metaAhorroTotalKwh=round(sum(p.meta_ahorro_kwh for p in planes), 2),
            ahorroVerificadoTotalKwh=round(sum(p.ahorro_verificado_kwh or 0.0 for p in planes), 2),
            planes=[plan_accion_to_dto(p) for p in planes],
        )
