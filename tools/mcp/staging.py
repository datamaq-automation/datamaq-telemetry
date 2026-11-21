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
