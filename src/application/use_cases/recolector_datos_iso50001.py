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

DIAS_VENTANA_DEFECTO = 30
MAX_DIAS_HUECOS = 90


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


def _consumo_energia_por_dia(
    repo_telemetria: RepositorioTelemetriaPort,
    dispositivos_ids: list[str],
    desde: datetime,
    hasta: datetime,
) -> dict[date, float]:
    por_dia: dict[date, float] = defaultdict(float)
    for dev_id in dispositivos_ids:
        lecturas = repo_telemetria.listar_ultimos_acumulados_por_periodo(
            dev_id,
            desde=desde,
            granularidad="day",
        )
        if not lecturas:
            lecturas = repo_telemetria.listar_energias(dev_id, limite=5000, desde=desde)
        filtradas = sorted(
            (x for x in lecturas if desde <= x.registrado_en <= hasta),
            key=lambda x: x.registrado_en,
        )
        valores = [(x.registrado_en.date(), _extraer_kwh_acumulado(x)) for x in filtradas]
        validos = [(d, v) for d, v in valores if v is not None]
        for i, (dia, valor) in enumerate(validos):
            if i == 0:
                if len(validos) == 1:
                    por_dia[dia] += valor
                else:
                    por_dia.setdefault(dia, 0.0)
            else:
                delta = max(0.0, valor - validos[i - 1][1])
                por_dia[dia] += delta
    return dict(por_dia)


def _unidades_automate_en_ventana(
    repo_produccion_automate: RepositorioProduccionAutomatePort | None,
    dispositivos_ids: list[str],
    desde: datetime,
    hasta: datetime,
) -> float | None:
    if repo_produccion_automate is None or not dispositivos_ids:
        return None
    total = 0.0
    encontradas = False
    for dev_id in dispositivos_ids:
        lecturas = list(repo_produccion_automate.listar_por_ventana(dev_id, desde, hasta))
        if not lecturas:
            continue
        encontradas = True
        por_canal: dict[int, list[int]] = defaultdict(list)
        for lec in sorted(lecturas, key=lambda x: x.t_utc):
            por_canal[lec.canal].append(lec.acumulado)
        for acumulados in por_canal.values():
            if len(acumulados) == 1:
                total += max(0, acumulados[0])
            else:
                for i in range(1, len(acumulados)):
                    if acumulados[i] >= acumulados[i - 1]:
                        total += acumulados[i] - acumulados[i - 1]
    if not encontradas or total <= 0.0:
        return None
    return float(total)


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
    if repo_telemetria is None or repo_dispositivos is None:
        huecos.append("Sin repositorio de telemetría/dispositivos para consultar telemetry_energy.")
        return DatosPeriodoIso(
            energia_real_kwh=None, unidades_producidas=unidades_producidas, horas_periodo=horas_eff, huecos=huecos
        )

    dispositivos = repo_dispositivos.listar(planta_id=planta_id)
    dispositivos_ids = [d.id for d in dispositivos]
    if not dispositivos_ids:
        huecos.append(f"La planta '{planta_id}' no tiene dispositivos registrados para leer telemetry_energy.")
        return DatosPeriodoIso(
            energia_real_kwh=None, unidades_producidas=unidades_producidas, horas_periodo=horas_eff, huecos=huecos
        )

    por_dia = _consumo_energia_por_dia(repo_telemetria, dispositivos_ids, inicio, fin)
    total_dias = min(MAX_DIAS_HUECOS, max(1, (fin.date() - inicio.date()).days + 1))
    serie_diaria: list[tuple[str, float]] = []
    for offset in range(total_dias):
        dia = inicio.date() + timedelta(days=offset)
        if dia in por_dia:
            serie_diaria.append((dia.isoformat(), round(por_dia[dia], 3)))
        else:
            huecos.append(f"Sin lecturas en telemetry_energy para el período {dia.isoformat()}.")

    energia_total = round(sum(v for _, v in serie_diaria), 3) if serie_diaria else None
    unidades_eff = (
        unidades_producidas
        if unidades_producidas is not None
        else _unidades_automate_en_ventana(repo_produccion_automate, dispositivos_ids, inicio, fin)
    )
    if unidades_eff is None:
        huecos.append("Sin registros de producción en Automate para el período; EnPI calculado solo sobre energía.")

    return DatosPeriodoIso(
        energia_real_kwh=energia_total,
        unidades_producidas=unidades_eff,
        horas_periodo=horas_eff,
        huecos=huecos,
        serie_diaria=serie_diaria,
    )
