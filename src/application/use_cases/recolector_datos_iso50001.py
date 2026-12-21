"""src/application/use_cases/recolector_datos_iso50001.py — Recolección de energía, producción y tarifa para ISO 50001 / CUSUM."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from src.domain.automate.ports import RepositorioProduccionAutomatePort
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)
from src.domain.telemetria.servicios.arbol_unifilar import ArbolUnifilarService

DIAS_VENTANA_DEFECTO = 30
MAX_DIAS_HUECOS = 90
DIAS_MARGEN_PUNTA_INICIAL = 7


@dataclass(frozen=True)
class ContextoTarifario:
    distribuidora: str | None
    tarifa: str | None
    detalle_tarifa: str


@dataclass(frozen=True)
class DatosPeriodoIso:
    energia_real_kwh: float | None
    unidades_producidas: float | None
    horas_periodo: float
    huecos: list[str] = field(default_factory=list)
    serie_diaria: list[tuple[str, float]] = field(default_factory=list)
    produccion_diaria: dict[str, float] = field(default_factory=dict)
    horas_por_dia: dict[str, float] = field(default_factory=dict)


def resolver_contexto_tarifario(
    repo_org: RepositorioOrganizacionesPort,
    planta_id: str,
) -> ContextoTarifario:
    """Resuelve distribuidora y tarifa desde facturas o nodo acometida de la planta."""
    facturas = repo_org.obtener_facturas_planta(planta_id)
    distribuidora: str | None = None
    tarifa: str | None = None
    for f in facturas:
        if distribuidora is None and getattr(f, "proveedor", None):
            distribuidora = str(f.proveedor)
        if tarifa is None and getattr(f, "tarifa", None):
            tarifa = str(f.tarifa)
        if distribuidora and tarifa:
            break

    if distribuidora is None:
        nodos = repo_org.obtener_nodos_unifilar(planta_id)
        for n in nodos:
            if getattr(n, "distribuidora", None):
                distribuidora = str(n.distribuidora)
                break

    dist_txt = distribuidora or "no declarada"
    tarifa_txt = tarifa or "no declarada"
    detalle = f"Distribuidora: {dist_txt} | Tarifa: {tarifa_txt}"
    return ContextoTarifario(distribuidora=distribuidora, tarifa=tarifa, detalle_tarifa=detalle)


def calcular_enpi(
    energia_kwh: float | None,
    unidades_producidas: float | None,
) -> tuple[Literal["energia_por_unidad", "solo_energia", "sin_datos"], float | None, str | None]:
    """EnPI = energía por unidad cuando hay producción; si no hay, solo energía."""
    if energia_kwh is None or energia_kwh <= 0.0:
        return "sin_datos", None, None
    if unidades_producidas is not None and unidades_producidas > 0.0:
        return "energia_por_unidad", round(energia_kwh / unidades_producidas, 4), "kWh/unidad"
    return "solo_energia", round(energia_kwh, 3), "kWh"


def _extraer_kwh_acumulado(item: object) -> float | None:
    for attr in ("energia_activa_importada", "energia_activa_neta"):
        valor = getattr(item, attr, None)
        if valor is not None:
            kwh = getattr(valor, "kwh", valor)
            if kwh is not None:
                return float(kwh)
    return None


def _resolver_medidores_frontera(repo_org: RepositorioOrganizacionesPort, planta_id: str) -> list[str]:
    nodos = repo_org.obtener_nodos_unifilar(planta_id)
    if not nodos:
        return []
    arbol = ArbolUnifilarService.desde(nodos)
    raices = [n for n in nodos if n.parent_id is None]
    medidores: list[str] = []
    for raiz in raices:
        for dev_id in arbol.medidores_frontera(raiz.id):
            if dev_id not in medidores:
                medidores.append(dev_id)
    return medidores


def _obtener_lecturas_con_margen(
    repo_telemetria: RepositorioTelemetriaPort,
    dev_id: str,
    desde_consulta: datetime,
) -> list[tuple[datetime, float]]:
    lecturas = repo_telemetria.listar_ultimos_acumulados_por_periodo(
        dev_id,
        desde=desde_consulta,
        granularidad="day",
    )
    if not lecturas:
        lecturas = repo_telemetria.listar_energias(dev_id, limite=5000, desde=desde_consulta)
    resultado: list[tuple[datetime, float]] = []
    for item in sorted(lecturas, key=lambda x: x.registrado_en):
        kwh = _extraer_kwh_acumulado(item)
        if kwh is not None:
            resultado.append((item.registrado_en, kwh))
    return resultado


def _horas_dia_en_ventana(dia: date, inicio: datetime, fin: datetime) -> float:
    dia_inicio = max(inicio, datetime(dia.year, dia.month, dia.day, tzinfo=timezone.utc))
    dia_fin = min(fin, datetime(dia.year, dia.month, dia.day, tzinfo=timezone.utc) + timedelta(days=1))
    return max(0.0, (dia_fin - dia_inicio).total_seconds() / 3600.0)


def _serie_diaria_energia(
    ultima_por_dia_por_medidor: list[dict[date, float]],
    inicio: datetime,
    fin: datetime,
) -> tuple[list[tuple[str, float]], dict[str, float], list[str]]:
    total_dias = min(MAX_DIAS_HUECOS, max(1, (fin.date() - inicio.date()).days + 1))
    serie_diaria: list[tuple[str, float]] = []
    horas_por_dia: dict[str, float] = {}
    huecos: list[str] = []
    for offset in range(total_dias):
        dia = inicio.date() + timedelta(days=offset)
        dia_anterior = dia - timedelta(days=1)
        dia_iso = dia.isoformat()
        horas_por_dia[dia_iso] = _horas_dia_en_ventana(dia, inicio, fin)
        if not all(dia in d and dia_anterior in d for d in ultima_por_dia_por_medidor):
            huecos.append(f"Sin lecturas en ambos bordes en telemetry_energy para el día {dia_iso}.")
            continue
        if any(d[dia] < d[dia_anterior] for d in ultima_por_dia_por_medidor):
            huecos.append(f"Contador reiniciado o reemplazado en telemetry_energy para el día {dia_iso}.")
            continue
        delta_dia = sum(d[dia] - d[dia_anterior] for d in ultima_por_dia_por_medidor)
        serie_diaria.append((dia_iso, round(delta_dia, 3)))
    return serie_diaria, horas_por_dia, huecos


def _recolectar_energia_frontera(
    repo_telemetria: RepositorioTelemetriaPort,
    medidores_frontera: list[str],
    inicio: datetime,
    fin: datetime,
) -> tuple[float | None, list[tuple[str, float]], dict[str, float], list[str]]:
    """Calcula energía total por puntas y serie diaria estricta (solo días con ambos bordes)."""
    desde_consulta = inicio - timedelta(days=DIAS_MARGEN_PUNTA_INICIAL)
    huecos: list[str] = []
    total_energia = 0.0
    puntas_completas = True
    ultima_por_dia_por_medidor: list[dict[date, float]] = []

    for dev_id in medidores_frontera:
        lecturas = _obtener_lecturas_con_margen(repo_telemetria, dev_id, desde_consulta)
        antes = [(ts, v) for ts, v in lecturas if ts < inicio]
        en_ventana = [(ts, v) for ts, v in lecturas if inicio <= ts <= fin]
        inicio_lectura = antes[-1] if antes else None
        fin_lectura = en_ventana[-1] if en_ventana and en_ventana[-1][0].date() == fin.date() else None

        if inicio_lectura is None or fin_lectura is None:
            puntas_completas = False
            huecos.append(
                f"Falta lectura de punta ({'inicial' if inicio_lectura is None else 'final'}) "
                f"en telemetry_energy para el medidor de frontera '{dev_id}'."
            )
        elif fin_lectura[1] < inicio_lectura[1]:
            puntas_completas = False
            huecos.append(
                f"Contador reiniciado o reemplazado en telemetry_energy para el medidor '{dev_id}' "
                f"(fin={fin_lectura[1]} < inicio={inicio_lectura[1]})."
            )
        else:
            total_energia += fin_lectura[1] - inicio_lectura[1]

        por_dia: dict[date, float] = {}
        for ts, v in lecturas:
            if ts <= fin:
                por_dia[ts.date()] = v
        ultima_por_dia_por_medidor.append(por_dia)

    serie_diaria, horas_por_dia, huecos_dias = _serie_diaria_energia(ultima_por_dia_por_medidor, inicio, fin)
    huecos.extend(huecos_dias)
    energia_final = round(total_energia, 3) if puntas_completas else None
    return energia_final, serie_diaria, horas_por_dia, huecos


def _unidades_automate_en_ventana(
    repo_produccion_automate: RepositorioProduccionAutomatePort | None,
    dispositivos_ids: list[str],
    desde: datetime,
    hasta: datetime,
) -> tuple[float | None, dict[str, float], list[str]]:
    if repo_produccion_automate is None or not dispositivos_ids:
        return None, {}, []
    desde_consulta = desde - timedelta(days=DIAS_MARGEN_PUNTA_INICIAL)
    total = 0.0
    canales_activos = 0
    canales_validos = 0
    huecos: list[str] = []
    por_dia_canales: list[dict[date, int]] = []

    for dev_id in dispositivos_ids:
        lecturas = list(repo_produccion_automate.listar_por_ventana(dev_id, desde_consulta, hasta))
        if not lecturas:
            continue
        por_canal: dict[int, list[tuple[datetime, int]]] = defaultdict(list)
        for lec in sorted(lecturas, key=lambda x: x.t_utc):
            por_canal[lec.canal].append((lec.t_utc, lec.acumulado))
        for canal, serie in por_canal.items():
            canales_activos += 1
            antes = [(ts, a) for ts, a in serie if ts < desde]
            en_ventana = [(ts, a) for ts, a in serie if desde <= ts <= hasta]
            inicio_lec = antes[-1] if antes else None
            fin_lec = en_ventana[-1] if en_ventana else None
            if inicio_lec is None or fin_lec is None:
                huecos.append(f"Falta lectura de punta en Automate para '{dev_id}' canal {canal}.")
                continue
            if fin_lec[1] < inicio_lec[1]:
                huecos.append(
                    f"Contador reiniciado o reemplazado en Automate para '{dev_id}' canal {canal} "
                    f"(fin={fin_lec[1]} < inicio={inicio_lec[1]})."
                )
                continue
            canales_validos += 1
            total += fin_lec[1] - inicio_lec[1]
            por_dia_canales.append({ts.date(): a for ts, a in serie if ts <= hasta})

    if canales_activos == 0 or canales_validos != canales_activos:
        return None, {}, huecos

    prod_diaria: dict[str, float] = {}
    total_dias = min(MAX_DIAS_HUECOS, max(1, (hasta.date() - desde.date()).days + 1))
    for offset in range(total_dias):
        dia = desde.date() + timedelta(days=offset)
        dia_ant = dia - timedelta(days=1)
        if all(dia in c and dia_ant in c and c[dia] >= c[dia_ant] for c in por_dia_canales):
            prod_diaria[dia.isoformat()] = float(sum(c[dia] - c[dia_ant] for c in por_dia_canales))
    return float(total), prod_diaria, huecos


def recolectar_datos_periodo_iso(
    repo_org: RepositorioOrganizacionesPort,
    planta_id: str,
    repo_telemetria: RepositorioTelemetriaPort | None = None,
    repo_dispositivos: RepositorioDispositivosPort | None = None,
    repo_produccion_automate: RepositorioProduccionAutomatePort | None = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    horas_periodo: float | None = None,
    energia_real_kwh: float | None = None,
    unidades_producidas: float | None = None,
) -> DatosPeriodoIso:
    """Recolecta energía desde `telemetry_energy` y producción desde Automate sin inventar datos."""
    ahora = datetime.now(timezone.utc)
    fin = hasta or ahora
    inicio = desde or (fin - timedelta(days=DIAS_VENTANA_DEFECTO))
    horas_eff = (
        horas_periodo if horas_periodo is not None else max(1.0, round((fin - inicio).total_seconds() / 3600.0, 2))
    )

    if energia_real_kwh is not None:
        return DatosPeriodoIso(
            energia_real_kwh=energia_real_kwh,
            unidades_producidas=unidades_producidas,
            horas_periodo=horas_eff,
        )

    huecos: list[str] = []
    if repo_telemetria is None:
        huecos.append("Sin repositorio de telemetría para consultar telemetry_energy.")
        return DatosPeriodoIso(
            energia_real_kwh=None, unidades_producidas=unidades_producidas, horas_periodo=horas_eff, huecos=huecos
        )

    medidores_frontera = _resolver_medidores_frontera(repo_org, planta_id)
    if not medidores_frontera:
        huecos.append(f"La planta '{planta_id}' no tiene medidor de frontera definido en su unifilar.")
        return DatosPeriodoIso(
            energia_real_kwh=None, unidades_producidas=unidades_producidas, horas_periodo=horas_eff, huecos=huecos
        )

    energia_total, serie_diaria, horas_por_dia, huecos_energia = _recolectar_energia_frontera(
        repo_telemetria, medidores_frontera, inicio, fin
    )
    huecos.extend(huecos_energia)

    dispositivos_automate = (
        [d.id for d in repo_dispositivos.listar(planta_id=planta_id)]
        if repo_dispositivos is not None
        else medidores_frontera
    ) or medidores_frontera
    if unidades_producidas is not None:
        unidades_eff: float | None = unidades_producidas
        prod_diaria: dict[str, float] = {}
    else:
        unidades_eff, prod_diaria, huecos_automate = _unidades_automate_en_ventana(
            repo_produccion_automate, dispositivos_automate, inicio, fin
        )
        huecos.extend(huecos_automate)
        if unidades_eff is None and not huecos_automate:
            huecos.append("Sin registros de producción en Automate para el período.")

    return DatosPeriodoIso(
        energia_real_kwh=energia_total,
        unidades_producidas=unidades_eff,
        horas_periodo=horas_eff,
        huecos=huecos,
        serie_diaria=serie_diaria,
        produccion_diaria=prod_diaria,
        horas_por_dia=horas_por_dia,
    )
