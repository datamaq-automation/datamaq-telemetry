"""src/application/use_cases/consultar_ahorros_cusum.py — Cálculo de ahorros y curva CUSUM frente a EnB (ISO 50006)."""

from datetime import datetime, timezone
from typing import Literal

from src.application.dtos.sge_dto import AhorrosCusumResponseDTO, PuntoCusumDTO
from src.application.use_cases.recolector_datos_iso50001 import (
    ContextoTarifario,
    calcular_enpi,
    recolectar_datos_periodo_iso,
    resolver_contexto_tarifario,
)
from src.domain.automate.ports import RepositorioProduccionAutomatePort
from src.domain.produccion.servicios.calculador_ahorros_iso import (
    CalculadorAhorrosIsoService,
    LineaBaseCongelada,
)
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)


class LineaBaseNoEncontradaError(Exception):
    pass


class ConsultarAhorrosCusumUseCase:
    def __init__(
        self,
        repo_organizaciones: RepositorioOrganizacionesPort,
        repo_telemetria: RepositorioTelemetriaPort | None = None,
        repo_dispositivos: RepositorioDispositivosPort | None = None,
        repo_produccion_automate: RepositorioProduccionAutomatePort | None = None,
    ) -> None:
        self._repo_org = repo_organizaciones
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
        historico_ahorros: list[float] | None = None,
        desde: datetime | None = None,
        hasta: datetime | None = None,
    ) -> AhorrosCusumResponseDTO:
        planta = self._repo_org.obtener_planta_por_id(planta_id)
        if not planta:
            raise PlantaNoEncontradaError(f"Planta {planta_id} no encontrada.")

        enb = self._resolver_enb(planta_id, linea_base_id)
        ctx_tarifa = resolver_contexto_tarifario(self._repo_org, planta_id)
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

        if datos.energia_real_kwh is None or (enb.sec_referencia > 0.0 and datos.unidades_producidas is None):
            motivo = (
                "Sin datos reales en telemetry_energy para el período; se reportan los huecos sin calcular ahorros."
                if datos.energia_real_kwh is None
                else "La EnB depende de producción (SEC > 0) y no hay datos de producción en Automate; no se calcula ahorro."
            )
            return self._respuesta_sin_datos(
                planta_id, enb, enpi_tipo, enpi_valor, enpi_unidad, datos.huecos, ctx_tarifa, motivo
            )

        resultado = CalculadorAhorrosIsoService.evaluar_periodo(
            linea_base=enb,
            unidades_producidas=datos.unidades_producidas or 0.0,
            horas_periodo=datos.horas_periodo,
            energia_real_kwh=datos.energia_real_kwh,
        )

        puntos = self._construir_puntos_cusum(
            resultado_ahorro=resultado.ahorro_kwh,
            energia_real_kwh=datos.energia_real_kwh,
            energia_esperada_kwh=resultado.energia_esperada_kwh,
            historico_ahorros=historico_ahorros,
            serie_diaria=datos.serie_diaria,
        )

        return AhorrosCusumResponseDTO(
            planta_id=planta_id,
            linea_base_id=enb.id,
            linea_base_nombre=enb.nombre,
            ahorro_total_kwh=resultado.ahorro_kwh,
            ahorro_porcentual=resultado.ahorro_porcentual,
            es_mejora=resultado.es_mejora,
            detalle=resultado.detalle,
            puntos_cusum=puntos,
            enpi_tipo=enpi_tipo,
            enpi_valor=enpi_valor,
            enpi_unidad=enpi_unidad,
            huecos=datos.huecos,
            distribuidora=ctx_tarifa.distribuidora,
            tarifa=ctx_tarifa.tarifa,
            detalle_tarifa=ctx_tarifa.detalle_tarifa,
        )

    def _resolver_enb(self, planta_id: str, linea_base_id: str | None) -> LineaBaseCongelada:
        lineas_raw = self._repo_org.obtener_lineas_base_planta(planta_id)
        if not lineas_raw:
            raise LineaBaseNoEncontradaError(
                f"No hay Líneas de Base Energética (EnB) declaradas para la planta {planta_id} en organizaciones.yml."
            )
        lb_data = (
            next((lb for lb in lineas_raw if lb.get("id") == linea_base_id), None)
            if linea_base_id
            else next((lb for lb in lineas_raw if lb.get("activa", True)), lineas_raw[0])
        )
        if not lb_data:
            raise LineaBaseNoEncontradaError(f"Línea de base {linea_base_id} no encontrada.")
        return LineaBaseCongelada(
            id=str(lb_data["id"]),
            nombre=str(lb_data.get("nombre", "EnB")),
            sec_referencia=float(lb_data.get("sec_referencia_kwh_unidad", 0.1)),
            potencia_base_kw=float(lb_data.get("potencia_base_kw", 0.0)),
            periodo_referencia_desde=datetime.now(timezone.utc),
            periodo_referencia_hasta=datetime.now(timezone.utc),
            congelada_en=datetime.now(timezone.utc),
        )

    @staticmethod
    def _respuesta_sin_datos(
        planta_id: str,
        enb: LineaBaseCongelada,
        enpi_tipo: Literal["energia_por_unidad", "solo_energia", "sin_datos"],
        enpi_valor: float | None,
        enpi_unidad: str | None,
        huecos: list[str],
        ctx_tarifa: ContextoTarifario,
        detalle: str,
    ) -> AhorrosCusumResponseDTO:
        return AhorrosCusumResponseDTO(
            planta_id=planta_id,
            linea_base_id=enb.id,
            linea_base_nombre=enb.nombre,
            ahorro_total_kwh=None,
            ahorro_porcentual=None,
            es_mejora=None,
            detalle=detalle,
            puntos_cusum=[],
            enpi_tipo=enpi_tipo,
            enpi_valor=enpi_valor,
            enpi_unidad=enpi_unidad,
            huecos=huecos,
            distribuidora=ctx_tarifa.distribuidora,
            tarifa=ctx_tarifa.tarifa,
            detalle_tarifa=ctx_tarifa.detalle_tarifa,
        )

    @staticmethod
    def _construir_puntos_cusum(
        resultado_ahorro: float,
        energia_real_kwh: float,
        energia_esperada_kwh: float,
        historico_ahorros: list[float] | None,
        serie_diaria: list[tuple[str, float]],
    ) -> list[PuntoCusumDTO]:
        if serie_diaria and historico_ahorros is None:
            n = len(serie_diaria)
            esperada_dia = round(energia_esperada_kwh / n, 2)
            ahorros_dias = [round(esperada_dia - kwh_dia, 3) for _, kwh_dia in serie_diaria]
            cusum_dias = CalculadorAhorrosIsoService.calcular_cusum(ahorros_dias)
            return [
                PuntoCusumDTO(
                    fecha=fecha,
                    energia_real_kwh=round(kwh_dia, 2),
                    energia_esperada_kwh=esperada_dia,
                    ahorro_kwh=a,
                    cusum_acumulado_kwh=c,
                )
                for (fecha, kwh_dia), a, c in zip(serie_diaria, ahorros_dias, cusum_dias, strict=False)
            ]

        ahorros_serie = historico_ahorros if historico_ahorros is not None else [resultado_ahorro]
        cusum_serie = CalculadorAhorrosIsoService.calcular_cusum(ahorros_serie)
        n_puntos = len(ahorros_serie) if ahorros_serie else 1
        return [
            PuntoCusumDTO(
                fecha=f"Punto {i}",
                energia_real_kwh=round(energia_real_kwh / n_puntos, 2),
                energia_esperada_kwh=round(energia_esperada_kwh / n_puntos, 2),
                ahorro_kwh=a,
                cusum_acumulado_kwh=c,
            )
            for i, (a, c) in enumerate(zip(ahorros_serie, cusum_serie, strict=False), start=1)
        ]
