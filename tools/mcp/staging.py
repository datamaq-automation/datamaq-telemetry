"""tools/mcp/staging.py — Herramientas preliminares no certificadas en staging para FastMCP.

Módulo de desacople (Issue #196, decisión 2026-11-11):
Aloja las herramientas analíticas pendientes de certificación individual sin registrarlas
en el catálogo activo de producción (sin decoradores `@mcp.tool()`), preservando sus contratos,
tipado estricto e implementaciones puras.
"""

from decimal import Decimal
from typing import Any

from mcp.server.fastmcp import Context

from tools.mcp.server import (
    _ejecutar_peticion,
    _resolver_token,
    _sin_ubicacion,
)


def _promedio(valores: list[float]) -> float | None:
    return sum(valores) / len(valores) if valores else None


# Tool #2 certificada y promovida a tools/mcp/server.py: datamaq_analizar_factor_potencia (Issue #201, Res. ENRE 628/2024).
# Tool #5 certificada y promovida a tools/mcp/server.py: datamaq_consultar_alertas (Épico #195).
# Tool #6 certificada y promovida a tools/mcp/server.py: datamaq_consultar_penalizaciones (Épico #195, Res. ENRE 628/2024).
# Tool #7 certificada y promovida a tools/mcp/server.py: datamaq_consultar_potencia_reciente (Épico #195, Res. ENRE 628/2024).


async def datamaq_consultar_facturas_distribuidora(
    planta_id: str,
    anio: int | None = None,
    ctx: Context | None = None,
) -> list[dict[str, Any]]:
    """Consulta el histórico oficial de facturas de la distribuidora para una planta.

    Recupera los comprobantes oficiales registrados en la tabla `facturas_distribuidora`
    de la base de datos (Edesur, Edenor, Edelap). Permite filtrar por año de facturación.

    Args:
        planta_id: Identificador único de la planta industrial.
        anio: Año calendario de cuatro dígitos para filtrar comprobantes (ej. 2026). Opcional.
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.

    Returns:
        Lista de facturas con período, distribuidora, total facturado en ARS,
        cargos de potencia y energía, recargos por exceso y penalizaciones reactivas.
    """
    token = _resolver_token(ctx)
    facturas_raw = await _ejecutar_peticion(
        "GET",
        f"/api/v1/sge/plantas/{planta_id}/facturas-distribuidora",
        token=token,
    )
    if not isinstance(facturas_raw, list):
        facturas_raw = [facturas_raw] if facturas_raw else []

    facturas_filtradas: list[dict[str, Any]] = []
    anio_str = str(anio) if anio is not None else None

    for f in facturas_raw:
        if not isinstance(f, dict):
            continue
        periodo = str(f.get("periodo") or "")
        if anio_str and not periodo.startswith(anio_str):
            continue

        item = {
            "id": f.get("id"),
            "planta_id": planta_id,
            "periodo": periodo,
            "distribuidora": f.get("proveedor") or f.get("distribuidora") or "s/d",
            "tarifa": f.get("tarifa"),
            "total_facturado_ars": f.get("importe_total_ars") or f.get("total_facturado_ars") or 0.0,
            "cargos_potencia_ars": f.get("importe_potencia_ars") or f.get("cargos_potencia_ars") or 0.0,
            "cargos_energia_ars": f.get("importe_energia_ars") or f.get("cargos_energia_ars") or 0.0,
            "recargo_exceso_ars": f.get("recargo_exceso_ars") or 0.0,
            "penalizacion_reactiva_ars": f.get("penalizacion_reactiva_ars") or 0.0,
            "otros_impuestos_ars": f.get("importe_impuestos_ars") or f.get("otros_cargos_impuestos_ars") or 0.0,
            "csc_kw": f.get("potencia_contratada_punta_kw") or f.get("csc_kw"),
            "adquirida_kw": f.get("potencia_adquirida_punta_kw") or f.get("adquirida_kw"),
        }
        facturas_filtradas.append(item)

    return _sin_ubicacion(facturas_filtradas)


def datamaq_auditar_balance_factura(
    total_facturado_ars: float,
    cargo_potencia_ars: float,
    cargo_energia_ars: float,
    recargo_exceso_ars: float,
    penalizacion_reactiva_ars: float,
    otros_impuestos_ars: float,
) -> dict[str, Any]:
    """Audita de forma determinista el balance de componentes de una factura eléctrica.

    Verifica la igualdad contable entre el total facturado y la suma de sus componentes:
    `total_facturado == cargo_potencia + cargo_energia + recargo_exceso + penalizacion_reactiva + otros_impuestos`
    con una tolerancia estricta de |Δ| <= $1,00 ARS para absorber redondeos de centavos.

    Args:
        total_facturado_ars: Monto total final facturado en pesos argentinos (ARS).
        cargo_potencia_ars: Cargo fijo o por capacidad de potencia convenida/adquirida.
        cargo_energia_ars: Cargo variable por energía activa consumida.
        recargo_exceso_ars: Recargo tarifario por exceso de potencia contratada (ENRE 303).
        penalizacion_reactiva_ars: Penalización por bajo factor de potencia / reactiva (ENRE 628).
        otros_impuestos_ars: Impuestos (IVA, tasas municipales, fondos provinciales).

    Returns:
        Dict con estado de cuadratura (bool), discrepancia en ARS y detalle de componentes.
    """
    t = Decimal(str(total_facturado_ars))
    cp = Decimal(str(cargo_potencia_ars))
    ce = Decimal(str(cargo_energia_ars))
    re = Decimal(str(recargo_exceso_ars))
    pr = Decimal(str(penalizacion_reactiva_ars))
    oi = Decimal(str(otros_impuestos_ars))

    suma = cp + ce + re + pr + oi
    discrepancia = t - suma
    tolerancia = Decimal("1.00")
    esta_cuadrada = abs(discrepancia) <= tolerancia

    return {
        "cuadra": esta_cuadrada,
        "discrepancia_ars": float(discrepancia),
        "total_facturado_ars": float(t),
        "suma_componentes_ars": float(suma),
        "tolerancia_maxima_ars": 1.00,
        "detalle": {
            "cargo_potencia_ars": float(cp),
            "cargo_energia_ars": float(ce),
            "recargo_exceso_ars": float(re),
            "penalizacion_reactiva_ars": float(pr),
            "otros_impuestos_ars": float(oi),
        },
        "mensaje": (
            "La factura se encuentra balanceada contablemente dentro de la tolerancia de $1,00 ARS."
            if esta_cuadrada
            else f"Discrepancia contable de ${abs(discrepancia):.2f} ARS excede la tolerancia permitida ($1,00 ARS)."
        ),
    }


async def datamaq_diagnosticar_anomalias_electricas(
    dispositivo_id: str,
    horas: int = 24,
    ctx: Context | None = None,
) -> dict[str, Any]:
    """Evalúa desbalances de fase y anomalías de tensión y corriente en un medidor.

    Analiza las lecturas instantáneas y alertas del medidor en la ventana especificada,
    detectando desbalances de tensión y corriente superiores al umbral crítico del 15%,
    subtensiones, sobretensiones y alertas abiertas.

    Args:
        dispositivo_id: Identificador del medidor o equipo.
        horas: Ventana temporal de análisis en horas (por defecto 24, máx 720).
        ctx: Contexto de ejecución FastMCP inyectado automáticamente.

    Returns:
        Diagnóstico de calidad eléctrica con porcentajes de desbalance, conteo de
        anomalías y alertas activas de tensión y corriente.
    """
    token = _resolver_token(ctx)
    lecturas = await _ejecutar_peticion(
        "GET",
        f"/api/v1/telemetria/instantaneous/{dispositivo_id}",
        token=token,
        params={"hours": min(max(horas, 1), 720), "granularity": "auto", "limit": 5000},
    )
    alertas_resp = await _ejecutar_peticion(
        "GET",
        f"/api/v1/telemetria/alerts/{dispositivo_id}",
        token=token,
        params={"solo_abiertas": True, "limit": 100},
    )

    alertas = alertas_resp if isinstance(alertas_resp, list) else []
    lista_lecturas = lecturas if isinstance(lecturas, list) else []

    desbalances_tension: list[float] = []
    desbalances_corriente: list[float] = []
    anomalias_sobretension = 0
    anomalias_subtension = 0

    for lectura in lista_lecturas:
        if not isinstance(lectura, dict):
            continue
        desb_v = lectura.get("desbalance_tension")
        if desb_v is not None:
            desbalances_tension.append(float(desb_v))
        else:
            vr = lectura.get("voltage_a") or lectura.get("voltage_linea_V")
            vs = lectura.get("voltage_b")
            vt = lectura.get("voltage_c")
            if vr is not None and vs is not None and vt is not None:
                v_avg = (float(vr) + float(vs) + float(vt)) / 3.0
                if v_avg > 0:
                    max_dev = max(abs(float(vr) - v_avg), abs(float(vs) - v_avg), abs(float(vt) - v_avg))
                    desbalances_tension.append((max_dev / v_avg) * 100.0)

        cr = lectura.get("current_a")
        cs = lectura.get("current_b")
        ct = lectura.get("current_c")
        if cr is not None and cs is not None and ct is not None:
            c_avg = (float(cr) + float(cs) + float(ct)) / 3.0
            if c_avg > 1.0:
                max_dev_c = max(abs(float(cr) - c_avg), abs(float(cs) - c_avg), abs(float(ct) - c_avg))
                desbalances_corriente.append((max_dev_c / c_avg) * 100.0)

        for v_val in (lectura.get("voltage_a"), lectura.get("voltage_b"), lectura.get("voltage_c")):
            if v_val is not None:
                val = float(v_val)
                if val > 242.0:
                    anomalias_sobretension += 1
                elif 0 < val < 198.0:
                    anomalias_subtension += 1

    max_desbalance_v = max(desbalances_tension) if desbalances_tension else 0.0
    prom_desbalance_v = (sum(desbalances_tension) / len(desbalances_tension)) if desbalances_tension else 0.0
    max_desbalance_c = max(desbalances_corriente) if desbalances_corriente else 0.0

    umbral_excedido = max_desbalance_v > 15.0 or max_desbalance_c > 15.0

    return _sin_ubicacion(
        {
            "dispositivo_id": dispositivo_id,
            "horas_analizadas": horas,
            "muestras_analizadas": len(lista_lecturas),
            "desbalance_tension_max_pct": round(max_desbalance_v, 2),
            "desbalance_tension_promedio_pct": round(prom_desbalance_v, 2),
            "desbalance_corriente_max_pct": round(max_desbalance_c, 2),
            "supera_umbral_critico_15_pct": umbral_excedido,
            "anomalias_sobretension_count": anomalias_sobretension,
            "anomalias_subtension_count": anomalias_subtension,
            "alertas_abiertas_count": len(alertas),
            "alertas_abiertas": [
                {
                    "tipo_alerta": a.get("tipo_alerta"),
                    "severidad": a.get("severidad"),
                    "mensaje": a.get("mensaje"),
                    "fecha_inicio": a.get("fecha_inicio"),
                }
                for a in alertas
                if isinstance(a, dict)
            ],
            "diagnostico": (
                "Calidad de suministro degradada: se detectaron desbalances superiores al 15% o tensiones fuera de norma."
                if (umbral_excedido or anomalias_sobretension > 0 or anomalias_subtension > 0)
                else "Parámetros eléctricos dentro de tolerancia operativa normal."
            ),
        }
    )
