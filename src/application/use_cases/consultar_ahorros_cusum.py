"""src/application/use_cases/consultar_ahorros_cusum.py — Cálculo de ahorros y curva CUSUM frente a EnB (ISO 50006)."""

from datetime import date, datetime, timezone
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
    ResultadoAhorroEnergia,
)
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)


class LineaBaseNoEncontradaError(Exception):
    pass


class LineaBaseInvalidaError(Exception):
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

        try:
            enb = self._resolver_enb(planta_id, linea_base_id)
        except LineaBaseInvalidaError as exc:
            huecos_enb = [str(exc), *datos.huecos]
            return self._respuesta_enb_invalida(
                planta_id, linea_base_id, enpi_tipo, enpi_valor, enpi_unidad, huecos_enb, ctx_tarifa, str(exc)
            )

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
            horas_periodo=datos.horas_periodo,
            enb=enb,
            historico_ahorros=historico_ahorros,
            serie_diaria=datos.serie_diaria,
            produccion_diaria=datos.produccion_diaria,
            horas_por_dia=datos.horas_por_dia,
        )

        return self._respuesta_exitosa(
            planta_id, enb, resultado, puntos, enpi_tipo, enpi_valor, enpi_unidad, datos.huecos, ctx_tarifa
        )

    @staticmethod
    def _respuesta_exitosa(
        planta_id: str,
        enb: LineaBaseCongelada,
        resultado: ResultadoAhorroEnergia,
        puntos: list[PuntoCusumDTO],
        enpi_tipo: Literal["energia_por_unidad", "solo_energia", "sin_datos"],
        enpi_valor: float | None,
        enpi_unidad: str | None,
        huecos: list[str],
        ctx_tarifa: ContextoTarifario,
    ) -> AhorrosCusumResponseDTO:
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
            huecos=huecos,
            distribuidora=ctx_tarifa.distribuidora,
            tarifa=ctx_tarifa.tarifa,
            detalle_tarifa=ctx_tarifa.detalle_tarifa,
        )

    @staticmethod
    def _parsear_fecha_enb(valor: object, campo: str) -> datetime:
        if isinstance(valor, datetime):
            return valor if valor.tzinfo is not None else valor.replace(tzinfo=timezone.utc)
        if isinstance(valor, date):
            return datetime(valor.year, valor.month, valor.day, tzinfo=timezone.utc)
        if isinstance(valor, str) and valor.strip():
            try:
                parsed = datetime.fromisoformat(valor.strip().replace("Z", "+00:00"))
                return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
            except ValueError as exc:
                raise LineaBaseInvalidaError(f"Fecha inválida en '{campo}' de la EnB.") from exc
        raise LineaBaseInvalidaError(f"Falta el campo obligatorio '{campo}' en la EnB.")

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

        sec_raw = lb_data.get("sec_referencia_kwh_unidad")
        pot_raw = lb_data.get("potencia_base_kw")
        if sec_raw is None or pot_raw is None:
            raise LineaBaseInvalidaError("La EnB es inválida: faltan 'sec_referencia_kwh_unidad' o 'potencia_base_kw'.")
        ref_desde = self._parsear_fecha_enb(
            lb_data.get("periodo_referencia_desde") or lb_data.get("periodoReferenciaDesde"),
            "periodo_referencia_desde",
        )
        ref_hasta = self._parsear_fecha_enb(
            lb_data.get("periodo_referencia_hasta") or lb_data.get("periodoReferenciaHasta"),
            "periodo_referencia_hasta",
        )
        congelada_en = self._parsear_fecha_enb(
            lb_data.get("congelada_en") or lb_data.get("congeladaEn"),
            "congelada_en",
        )
        return LineaBaseCongelada(
            id=str(lb_data["id"]),
            nombre=str(lb_data.get("nombre", "EnB")),
            sec_referencia=float(sec_raw),
            potencia_base_kw=float(pot_raw),
            periodo_referencia_desde=ref_desde,
            periodo_referencia_hasta=ref_hasta,
            congelada_en=congelada_en,
        )

    @staticmethod
    def _respuesta_enb_invalida(
        planta_id: str,
        linea_base_id: str | None,
        enpi_tipo: Literal["energia_por_unidad", "solo_energia", "sin_datos"],
        enpi_valor: float | None,
        enpi_unidad: str | None,
        huecos: list[str],
        ctx_tarifa: ContextoTarifario,
        detalle: str,
    ) -> AhorrosCusumResponseDTO:
        return AhorrosCusumResponseDTO(
            planta_id=planta_id,
            linea_base_id=linea_base_id or "enb-invalida",
            linea_base_nombre="EnB inválida",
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
        horas_periodo: float,
        enb: LineaBaseCongelada,
        historico_ahorros: list[float] | None,
        serie_diaria: list[tuple[str, float]],
        produccion_diaria: dict[str, float] | None = None,
        horas_por_dia: dict[str, float] | None = None,
    ) -> list[PuntoCusumDTO]:
        if serie_diaria and historico_ahorros is None:
            prod_map = produccion_diaria or {}
            horas_map = horas_por_dia or {}
            if enb.sec_referencia > 0.0 and not all(fecha in prod_map for fecha, _ in serie_diaria):
                return []
            esperadas: list[float] = []
            for fecha, _ in serie_diaria:
                horas_dia = horas_map.get(fecha, 24.0)
                if enb.sec_referencia > 0.0:
                    esp = round(enb.sec_referencia * prod_map[fecha] + enb.potencia_base_kw * horas_dia, 2)
                else:
                    esp = round(energia_esperada_kwh * (horas_dia / horas_periodo), 2)
                esperadas.append(esp)
            ahorros_dias = [round(esp - kwh_dia, 3) for (_, kwh_dia), esp in zip(serie_diaria, esperadas, strict=False)]
            cusum_dias = CalculadorAhorrosIsoService.calcular_cusum(ahorros_dias)
            return [
                PuntoCusumDTO(
                    fecha=fecha,
                    energia_real_kwh=round(kwh_dia, 2),
                    energia_esperada_kwh=esp,
                    ahorro_kwh=a,
                    cusum_acumulado_kwh=c,
                )
                for (fecha, kwh_dia), esp, a, c in zip(serie_diaria, esperadas, ahorros_dias, cusum_dias, strict=False)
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
