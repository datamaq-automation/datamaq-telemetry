# src/application/use_cases/reportar_consumo_periodo.py
import math
from datetime import datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

import structlog

from src.application.dtos.fastmcp_dto import ReporteConsumoPeriodoResponseDTO
from src.domain.telemetria.entities import LecturaInstantanea, NodoUnifilar
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import RepositorioOrganizacionesPort, RepositorioTelemetriaPort
from src.domain.telemetria.servicios.arbol_unifilar import ArbolUnifilarService
from src.domain.telemetria.value_objects import EsquemaPotencia, TipoNodoUnifilar

_log = structlog.get_logger(__name__)
_ZONA_ARGENTINA = ZoneInfo("America/Argentina/Buenos_Aires")


def clasificar_franja(momento: datetime) -> Literal["punta", "resto", "valle"]:
    """Clasifica un momento dado en franja horaria según cuadro tarifario industrial.

    Reglas (hora local America/Argentina/Buenos_Aires, UTC-3):
    - Valle: 23:00 a 05:00 (todos los días).
    - Punta: 18:00 a 23:00 (lunes a viernes hábiles).
    - Resto: 05:00 a 18:00 (lunes a viernes) y 05:00 a 23:00 (fines de semana).
    """
    m = momento if momento.tzinfo is not None else momento.replace(tzinfo=timezone.utc)
    local = m.astimezone(_ZONA_ARGENTINA)
    hora = local.hour
    weekday = local.weekday()  # 0=Lunes, 4=Viernes, 5=Sábado, 6=Domingo

    if hora >= 23 or hora < 5:
        return "valle"
    if weekday < 5 and (18 <= hora < 23):
        return "punta"
    return "resto"


class ReportarConsumoPeriodoUseCase:
    """Caso de uso para el reporte consolidado de consumo energético y segregación por franja horaria."""

    def __init__(
        self,
        repo_organizaciones: RepositorioOrganizacionesPort,
        repo_telemetria: RepositorioTelemetriaPort,
    ) -> None:
        self.repo_organizaciones = repo_organizaciones
        self.repo_telemetria = repo_telemetria

    @staticmethod
    def _extraer_kw(lectura: LecturaInstantanea) -> float:
        if lectura.potencia_activa_total is not None:
            return lectura.potencia_activa_total.vatios / 1000.0
        total = 0.0
        for f in (lectura.fase_r, lectura.fase_s, lectura.fase_t):
            if f is not None and f.potencia_activa is not None:
                total += f.potencia_activa.vatios
        return total / 1000.0

    @staticmethod
    def _extraer_kvar(lectura: LecturaInstantanea) -> float:
        if lectura.potencia_reactiva_total is not None:
            return lectura.potencia_reactiva_total.var / 1000.0
        total = 0.0
        for f in (lectura.fase_r, lectura.fase_s, lectura.fase_t):
            if f is not None and f.potencia_reactiva is not None:
                total += f.potencia_reactiva.var
        return total / 1000.0

    def _determinar_estado_franjas(
        self,
        acometida: NodoUnifilar | None,
        distribuidora: str | None,
        tarifa: str | None,
    ) -> Literal["configuradas", "franjas_no_configuradas"]:
        if acometida is None:
            return "franjas_no_configuradas"

        esquema = acometida.esquema_potencia
        if esquema == EsquemaPotencia.CAPACIDAD_UNICA.value:
            return "franjas_no_configuradas"

        if (
            esquema is None
            and acometida.capacidad_convenida_kw is not None
            and acometida.potencia_contratada_punta_kw is None
        ):
            return "franjas_no_configuradas"

        if not distribuidora or not tarifa:
            return "franjas_no_configuradas"

        tarifa_str = tarifa.upper()
        if tarifa_str.startswith("T1") or tarifa_str.startswith("T2"):
            return "franjas_no_configuradas"

        if (
            esquema == EsquemaPotencia.POR_FRANJA.value
            or acometida.potencia_contratada_punta_kw is not None
            or tarifa_str.startswith("T3")
            or tarifa_str.startswith("T5")
        ):
            return "configuradas"

        return "franjas_no_configuradas"

    @staticmethod
    def _normalizar_fechas(
        desde: datetime | None,
        hasta: datetime | None,
        dias: int | None,
    ) -> tuple[datetime, datetime]:
        if hasta is None:
            hasta = datetime.now(timezone.utc)
        elif hasta.tzinfo is None:
            hasta = hasta.replace(tzinfo=timezone.utc)
        else:
            hasta = hasta.astimezone(timezone.utc)

        if desde is None:
            dias_atras = dias if dias is not None and dias > 0 else 30
            desde = hasta - timedelta(days=dias_atras)
        elif desde.tzinfo is None:
            desde = desde.replace(tzinfo=timezone.utc)
        else:
            desde = desde.astimezone(timezone.utc)

        if desde > hasta:
            desde, hasta = hasta, desde
        return desde, hasta

    def _resolver_acometida_y_dispositivos(
        self, planta_id: str
    ) -> tuple[NodoUnifilar | None, list[str], str | None, str | None]:
        nodos = self.repo_organizaciones.obtener_nodos_unifilar(planta_id)
        acometida = next((n for n in nodos if n.tipo == TipoNodoUnifilar.ACOMETIDA), None)

        if acometida is not None:
            arbol = ArbolUnifilarService.desde(nodos)
            dispositivos_involucrados = arbol.medidores_frontera(acometida.id)
            distribuidora = acometida.distribuidora if isinstance(acometida.distribuidora, str) else None
            tarifa = acometida.categoria_tarifaria if isinstance(acometida.categoria_tarifaria, str) else None
        else:
            dispositivos_involucrados = []
            distribuidora = None
            tarifa = None

        if not distribuidora and hasattr(self.repo_organizaciones, "obtener_facturas_planta"):
            facturas = self.repo_organizaciones.obtener_facturas_planta(planta_id)
            if facturas and isinstance(facturas, (list, tuple)) and len(facturas) > 0:
                f_dist = getattr(facturas[0], "distribuidora", None)
                if isinstance(f_dist, str):
                    distribuidora = f_dist
                f_tarifa = getattr(facturas[0], "categoria_tarifaria", None)
                if isinstance(f_tarifa, str):
                    tarifa = f_tarifa
        return acometida, dispositivos_involucrados, distribuidora, tarifa

    def _procesar_acumuladores(
        self, dev_id: str, desde: datetime, hasta: datetime
    ) -> tuple[float, float, float, float, float, bool]:
        acumulados = self.repo_telemetria.listar_energias(dev_id, limite=100000, desde=desde)
        filtrados = [a for a in acumulados if a.registrado_en <= hasta and a.energia_activa_neta is not None]
        filtrados.sort(key=lambda a: a.registrado_en)

        if len(filtrados) < 2:
            return 0.0, 0.0, 0.0, 0.0, 0.0, False

        tot_p, tot_q, p_punta, p_resto, p_valle = 0.0, 0.0, 0.0, 0.0, 0.0
        for i in range(1, len(filtrados)):
            ant, act = filtrados[i - 1], filtrados[i]
            if ant.energia_activa_neta is None or act.energia_activa_neta is None:
                continue
            delta_p = act.energia_activa_neta.kwh - ant.energia_activa_neta.kwh
            if delta_p < 0.0:
                continue
            delta_q = 0.0
            if ant.energia_reactiva_neta is not None and act.energia_reactiva_neta is not None:
                delta_q = max(0.0, act.energia_reactiva_neta.kvarh - ant.energia_reactiva_neta.kvarh)

            tot_p += delta_p
            tot_q += delta_q
            franja = clasificar_franja(act.registrado_en)
            if franja == "punta":
                p_punta += delta_p
            elif franja == "valle":
                p_valle += delta_p
            else:
                p_resto += delta_p
        return tot_p, tot_q, p_punta, p_resto, p_valle, True

    def _procesar_instantaneas(
        self, dev_id: str, desde: datetime, hasta: datetime
    ) -> tuple[float, float, float, float, float, bool]:
        instantaneas = self.repo_telemetria.listar_instantaneas(dev_id, limite=100000, desde=desde, hasta=hasta)
        instantaneas.sort(key=lambda x: x.registrado_en)
        if not instantaneas:
            return 0.0, 0.0, 0.0, 0.0, 0.0, False

        tot_p, tot_q, p_punta, p_resto, p_valle = 0.0, 0.0, 0.0, 0.0, 0.0
        if len(instantaneas) >= 2:
            for i in range(1, len(instantaneas)):
                ant, act = instantaneas[i - 1], instantaneas[i]
                dt_h = (act.registrado_en - ant.registrado_en).total_seconds() / 3600.0
                if dt_h <= 0.0:
                    continue
                dt_h = min(dt_h, 1.0) if dt_h > 2.0 else dt_h
                p_kw = (self._extraer_kw(ant) + self._extraer_kw(act)) / 2.0
                q_kvar = (self._extraer_kvar(ant) + self._extraer_kvar(act)) / 2.0
                dp, dq = p_kw * dt_h, q_kvar * dt_h
                tot_p += dp
                tot_q += dq
                franja = clasificar_franja(act.registrado_en)
                if franja == "punta":
                    p_punta += dp
                elif franja == "valle":
                    p_valle += dp
                else:
                    p_resto += dp
        else:
            inst = instantaneas[0]
            dp, dq = self._extraer_kw(inst) * 1.0, self._extraer_kvar(inst) * 1.0
            tot_p += dp
            tot_q += dq
            franja = clasificar_franja(inst.registrado_en)
            if franja == "punta":
                p_punta += dp
            elif franja == "valle":
                p_valle += dp
            else:
                p_resto += dp
        return tot_p, tot_q, p_punta, p_resto, p_valle, True

    def _acumular_consumos(
        self, dispositivos: list[str], desde: datetime, hasta: datetime
    ) -> tuple[float, float, float, float, float, bool]:
        tot_p, tot_q, punta, resto, valle = 0.0, 0.0, 0.0, 0.0, 0.0
        hubo_datos = False
        for dev_id in dispositivos:
            p, q, pu, re, va, ok = self._procesar_acumuladores(dev_id, desde, hasta)
            if not ok:
                p, q, pu, re, va, ok = self._procesar_instantaneas(dev_id, desde, hasta)
            if ok:
                hubo_datos = True
                tot_p += p
                tot_q += q
                punta += pu
                resto += re
                valle += va
        return tot_p, tot_q, punta, resto, valle, hubo_datos

    @staticmethod
    def _construir_descargo(
        estado_franjas: str,
        distribuidora: str | None,
        tarifa: str | None,
        esquema: str | None,
        hubo_datos: bool,
    ) -> str:
        if not hubo_datos:
            return "No se registraron lecturas de telemetría para los medidores de la acometida en el período seleccionado."
        if estado_franjas == "franjas_no_configuradas":
            return (
                f"La planta cuenta con esquema de potencia única ({esquema or 'capacidad_unica'}) o "
                f"carece de cuadro tarifario con franjas horarias configurado ({distribuidora or 'sin distribuidora'}, "
                f"{tarifa or 'sin tarifa'}). Se reporta el consumo acumulado total sin discriminación por bloques horarios."
            )
        dist_str = distribuidora.upper() if distribuidora else "DISTRIBUIDORA"
        tarifa_str = f" ({tarifa})" if tarifa else ""
        return (
            f"Cálculo de franjas horarias (punta, resto y valle) conforme al cuadro tarifario de {dist_str}{tarifa_str} "
            f"y marco regulatorio eléctrico argentino (hora local UTC-3). Los valores corresponden a la agregación "
            f"vectorial de los medidores frontera de la acometida."
        )

    def ejecutar(
        self,
        planta_id: str,
        periodo_desde: datetime | None = None,
        periodo_hasta: datetime | None = None,
        dias: int | None = None,
    ) -> ReporteConsumoPeriodoResponseDTO:
        planta = self.repo_organizaciones.obtener_planta_por_id(planta_id)
        if planta is None:
            raise PlantaNoEncontradaError(f"Planta {planta_id} no encontrada.")

        desde, hasta = self._normalizar_fechas(periodo_desde, periodo_hasta, dias)
        acometida, dispositivos, distribuidora, tarifa = self._resolver_acometida_y_dispositivos(planta_id)
        estado_franjas = self._determinar_estado_franjas(acometida, distribuidora, tarifa)

        tot_p, tot_q, punta, resto, valle, hubo_datos = self._acumular_consumos(dispositivos, desde, hasta)

        factor_potencia_medio = None
        if tot_p > 0.0 or tot_q > 0.0:
            s_total = math.sqrt(tot_p**2 + tot_q**2)
            factor_potencia_medio = round(tot_p / s_total, 2) if s_total > 0.0 else 1.0

        ret_punta = round(punta, 2) if estado_franjas == "configuradas" else None
        ret_resto = round(resto, 2) if estado_franjas == "configuradas" else None
        ret_valle = round(valle, 2) if estado_franjas == "configuradas" else None
        esquema = acometida.esquema_potencia if acometida else None
        descargo = self._construir_descargo(estado_franjas, distribuidora, tarifa, esquema, hubo_datos)

        return ReporteConsumoPeriodoResponseDTO(
            planta_id=planta_id,
            periodo_desde=desde,
            periodo_hasta=hasta,
            energia_activa_total_kwh=round(tot_p, 2),
            energia_reactiva_total_kvarh=round(tot_q, 2),
            energia_punta_kwh=ret_punta,
            energia_resto_kwh=ret_resto,
            energia_valle_kwh=ret_valle,
            factor_potencia_medio=factor_potencia_medio,
            estado_franjas=estado_franjas,
            distribuidora=distribuidora,
            tarifa=tarifa,
            dispositivos_involucrados=dispositivos,
            descargo_tecnico=descargo,
        )
