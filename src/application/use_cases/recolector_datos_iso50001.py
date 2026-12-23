"""src/application/use_cases/recolector_datos_iso50001.py — Recolección de energía, producción y tarifa para ISO 50001 / CUSUM."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from src.application.use_cases.calcular_produccion_automate import CalcularProduccionAutomateUseCase
from src.domain.automate.produccion import DetalleProduccion
from src.domain.telemetria.ports import (
    RepositorioDispositivosPort,
    RepositorioOrganizacionesPort,
    RepositorioTelemetriaPort,
)
from src.domain.telemetria.servicios.arbol_unifilar import ArbolUnifilarService

DIAS_VENTANA_DEFECTO = 30
MAX_DIAS_HUECOS = 90
DIAS_MARGEN_PUNTA_INICIAL = 7
# El Automate publica el contador cada tanto, no a cada minuto: se exige una lectura en las últimas 24 horas.
MARGEN_PUNTA_FINAL_AUTOMATE = timedelta(hours=24)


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


def _hueco_de_automate(dev_id: str, detalle: DetalleProduccion, desde: datetime, hasta: datetime) -> str | None:
    """Motivo por el que no se conoce la producción del período, o None si las dos puntas están y la cuenta es firme."""
    base_en = detalle.total.base.t_utc if detalle.total.base else None
    if base_en is None or not desde - timedelta(days=DIAS_MARGEN_PUNTA_INICIAL) <= base_en < desde:
        return f"Falta lectura de punta (inicial) del contador total en Automate para '{dev_id}'."
    if detalle.ultima_en is None or detalle.ultima_en < hasta - MARGEN_PUNTA_FINAL_AUTOMATE:
        return f"Falta lectura de punta (final) del contador total en Automate para '{dev_id}'."
    if detalle.atrasadas:
        return f"El contador total del Automate '{dev_id}' retrocedió y no se conoce lo producido en ese tramo."
    return None


def _unidades_automate_en_ventana(
    produccion: CalcularProduccionAutomateUseCase | None,
    dispositivos_ids: list[str],
    desde: datetime,
    hasta: datetime,
) -> tuple[float | None, dict[str, float], list[str]]:
    """Suma los Automates de la planta con el cálculo del resumen de producción (#324).

    La única fuente es el contador total. El conteo anterior por flancos (`produccion_automate`) no se usa ni para
    períodos que solo tengan ese conteo: se informan como hueco.
    """
    if produccion is None or not dispositivos_ids:
        return None, {}, []
    detalles = {dev_id: produccion.detallar(dev_id, desde, hasta) for dev_id in dispositivos_ids}
    detalles = {dev_id: d for dev_id, d in detalles.items() if d.total.base is not None}  # los demás no cuentan
    if not detalles:
        return None, {}, []

    faltantes = [_hueco_de_automate(dev_id, d, desde, hasta) for dev_id, d in detalles.items()]
    huecos = [f for f in faltantes if f is not None]
    if huecos:
        return None, {}, huecos
    huecos = [
        f"El contador del Automate '{dev_id}' se reinició {d.total.reinicios} veces en el período: "
        "falta lo producido entre la última lectura y cada reinicio."
        for dev_id, d in detalles.items()
        if d.total.reinicios
    ]

    prod_diaria: dict[str, float] = {}
    sin_dato: list[str] = []
    for offset in range(
        min(MAX_DIAS_HUECOS, (hasta - timedelta(microseconds=1)).date().toordinal() - desde.date().toordinal() + 1)
    ):
        dia = desde.date() + timedelta(days=offset)
        if all(dia in d.por_dia for d in detalles.values()):
            prod_diaria[dia.isoformat()] = sum(d.por_dia[dia] for d in detalles.values())
        else:
            sin_dato.append(dia.isoformat())
    if sin_dato:
        huecos.append(
            f"Sin producción diaria del Automate, falta lectura ese día o el anterior: {', '.join(sin_dato)}."
        )
    return sum(d.total.unidades or 0.0 for d in detalles.values()), prod_diaria, huecos


def recolectar_datos_periodo_iso(
    repo_org: RepositorioOrganizacionesPort,
    planta_id: str,
    repo_telemetria: RepositorioTelemetriaPort | None = None,
    repo_dispositivos: RepositorioDispositivosPort | None = None,
    produccion: CalcularProduccionAutomateUseCase | None = None,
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
            produccion, dispositivos_automate, inicio, fin
        )
        huecos.extend(huecos_automate)
        if unidades_eff is None and not huecos_automate:
            huecos.append("Sin lecturas del contador total del Automate para el período.")

    return DatosPeriodoIso(
        energia_real_kwh=energia_total,
        unidades_producidas=unidades_eff,
        horas_periodo=horas_eff,
        huecos=huecos,
        serie_diaria=serie_diaria,
        produccion_diaria=prod_diaria,
        horas_por_dia=horas_por_dia,
    )
