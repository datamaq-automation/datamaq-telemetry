"""src/infrastructure/pdfplumber/cammesa_helpers.py"""

# Funciones auxiliares para extraer datos de facturas CAMMESA.

import re

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError


def _numero_ar(texto: str) -> float:
    """Convierte un importe en $ con formato AR ('21.031.736,78', '.' miles ',' decimal) a float.

    También sirve para números sin decimales pero con separador de miles ('1.332.048')."""
    limpio = texto.strip().replace(".", "").replace(",", ".")
    return float(limpio)

def _numero_coma(texto: str) -> float:
    """Convierte un número con coma decimal simple, sin separador de miles ('353,610' -> 353.61)."""
    return float(texto.strip().replace(",", "."))

_RE_MONEDA_AR = re.compile(r"^[\d.]+(?:,\d{1,2})?$")

_RE_CANTIDAD_MWH = re.compile(r"^[\d.]+,\d{2,3}$")

_RE_CANTIDAD_MW = re.compile(r"^[\d.]+,\d{2,3}$")

_RE_NUMERO_FACTURA_CAMMESA = re.compile(r"^\d{4}-\d{8}$")

def _extraer_potencia_mem(palabras: list[dict], fila_fn) -> tuple[float | None, float | None]:
    potencia_label = next(
        (p for p in palabras if p["text"] == "Potencia" and any(q["text"] == "Cargos" for q in fila_fn(p["top"]))),
        None,
    )
    pot_kw: float | None = None
    if potencia_label is not None:
        cand_pot = next((p for p in fila_fn(potencia_label["top"]) if _RE_CANTIDAD_MW.match(p["text"])), None)
        if cand_pot is not None:
            pot_kw = _numero_coma(cand_pot["text"]) * 1000

    subtotal_pot_label = next(
        (p for p in palabras if p["text"] == "POTENCIA" and any(q["text"] == "SUBTOTAL" for q in fila_fn(p["top"]))),
        None,
    )
    imp_pot: float | None = None
    if subtotal_pot_label is not None:
        cand_imp = next(
            (p for p in reversed(fila_fn(subtotal_pot_label["top"])) if _RE_MONEDA_AR.match(p["text"])), None
        )
        if cand_imp is not None:
            imp_pot = _numero_ar(cand_imp["text"])
    return pot_kw, imp_pot

def _extraer_adicionales_transporte(
    palabras: list[dict], fila_fn
) -> tuple[dict | None, float | None, dict | None, float | None]:
    adic_lbl = next(
        (p for p in palabras if p["text"] == "MEM" and any(q["text"] == "ADICIONALES" for q in fila_fn(p["top"]))),
        None,
    )
    imp_adic: float | None = None
    if adic_lbl is not None:
        cand_adic = next((p for p in reversed(fila_fn(adic_lbl["top"])) if _RE_MONEDA_AR.match(p["text"])), None)
        if cand_adic is not None:
            imp_adic = _numero_ar(cand_adic["text"])

    transp_lbl = next(
        (p for p in palabras if p["text"] == "TRANSPORTE" and any(q["text"] == "SUBTOTAL" for q in fila_fn(p["top"]))),
        None,
    )
    imp_transp: float | None = None
    if transp_lbl is not None:
        cand_transp = next((p for p in reversed(fila_fn(transp_lbl["top"])) if _RE_MONEDA_AR.match(p["text"])), None)
        if cand_transp is not None:
            imp_transp = _numero_ar(cand_transp["text"])
    return adic_lbl, imp_adic, transp_lbl, imp_transp

def _extraer_otros_cargos_mem(palabras: list[dict], top_desde: float, top_hasta: float) -> float | None:
    intermedias = [p for p in palabras if top_desde < p["top"] < top_hasta]
    filas: dict[float, list[dict]] = {}
    for p in intermedias:
        top_k = next((k for k in filas if abs(k - p["top"]) <= 2.0), None)
        if top_k is None:
            filas[p["top"]] = [p]
        else:
            filas[top_k].append(p)

    total_otros = 0.0
    hubo_otros = False
    for k in sorted(filas.keys()):
        fila_k = sorted(filas[k], key=lambda x: x["x0"])
        cand_imp = next((p for p in reversed(fila_k) if p["x0"] > 450 and _RE_MONEDA_AR.match(p["text"])), None)
        if cand_imp is not None:
            total_otros += _numero_ar(cand_imp["text"])
            hubo_otros = True
    return round(total_otros, 2) if hubo_otros else None

def _extraer_neto_total_impuestos(
    palabras: list[dict], fila_fn, top_transp: float | None
) -> tuple[float | None, float | None, float | None]:
    subtotal_neto_lbl = next(
        (p for p in palabras if p["text"] == "SUBTOTAL" and (top_transp is None or p["top"] > top_transp)),
        None,
    )
    imp_neto: float | None = None
    if subtotal_neto_lbl is not None:
        cand_neto = next(
            (p for p in reversed(fila_fn(subtotal_neto_lbl["top"])) if _RE_MONEDA_AR.match(p["text"])), None
        )
        if cand_neto is not None:
            imp_neto = _numero_ar(cand_neto["text"])

    total_lbl = next((p for p in palabras if p["text"] == "TOTAL"), None)
    imp_total: float | None = None
    if total_lbl is not None:
        candidatos = [
            p
            for p in palabras
            if p["top"] >= total_lbl["top"] - 1
            and p["top"] <= total_lbl["top"] + 3
            and _RE_MONEDA_AR.match(p["text"])
            and p["x0"] > total_lbl["x0"]
        ]
        if candidatos:
            imp_total = _numero_ar(max(candidatos, key=lambda p: p["x0"])["text"])

    imp_impuestos: float | None = None
    if subtotal_neto_lbl is not None and total_lbl is not None:
        filas_imp: dict[float, dict] = {}
        for p in palabras:
            if (
                subtotal_neto_lbl["top"] + 2 < p["top"] < total_lbl["top"] - 2
                and p["x0"] > 450
                and _RE_MONEDA_AR.match(p["text"])
            ):
                top_k = next((k for k in filas_imp if abs(k - p["top"]) <= 2.0), None)
                if top_k is None:
                    filas_imp[p["top"]] = p
                else:
                    if p["x0"] > filas_imp[top_k]["x0"]:
                        filas_imp[top_k] = p
        if filas_imp:
            imp_impuestos = round(sum(_numero_ar(p["text"]) for p in filas_imp.values()), 2)
        elif imp_neto is not None and imp_total is not None and imp_total > imp_neto:
            imp_impuestos = round(imp_total - imp_neto, 2)

    return imp_neto, imp_total, imp_impuestos

def _extraer_datos_principales_cammesa(
    palabras: list[dict],
    ruta_pdf: str,
) -> tuple[str, float, float, str]:
    """Extrae período, energía, importe y número de factura CAMMESA."""

    def fila(top: float, tolerancia: float = 1.5) -> list[dict]:
        return sorted(
            (p for p in palabras if abs(p["top"] - top) <= tolerancia),
            key=lambda p: p["x0"],
        )

    periodo_label = next((p for p in palabras if p["text"] == "Periodo"), None)
    energia_label = next((p for p in palabras if p["text"] == "Demandada"), None)
    subtotal_label = next(
        (
            p for p in palabras
            if p["text"] == "DEMANDADA"
            and any(q["text"] == "SUBTOTAL" for q in fila(p["top"]))
        ),
        None,
    )

    if periodo_label is None or energia_label is None or subtotal_label is None:
        raise FacturaDistribuidoraIlegibleError(
            f"No se pudieron ubicar las etiquetas obligatorias "
            f"(Periodo, Energía Demandada) de '{ruta_pdf}' con el parser de CAMMESA."
        )

    fechas = [
        p for p in fila(periodo_label["top"])
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", p["text"])
    ]
    cantidad = next(
        (p for p in fila(energia_label["top"]) if _RE_CANTIDAD_MWH.match(p["text"])),
        None,
    )
    importe = next(
        (
            p for p in reversed(fila(subtotal_label["top"]))
            if _RE_MONEDA_AR.match(p["text"])
        ),
        None,
    )
    numero = next(
        (p for p in palabras if _RE_NUMERO_FACTURA_CAMMESA.match(p["text"])),
        None,
    )

    if len(fechas) < 2 or cantidad is None or importe is None:
        raise FacturaDistribuidoraIlegibleError(
            f"No se pudieron extraer los valores obligatorios "
            f"(período o energía demandada) de '{ruta_pdf}' con el parser de CAMMESA."
        )

    _, mes, anio = fechas[-1]["text"].split("/")
    periodo = f"{anio}-{mes}"
    energia_kwh = _numero_coma(cantidad["text"]) * 1000

    return (
        periodo,
        energia_kwh,
        _numero_ar(importe["text"]),
        numero["text"] if numero else "",
    )

def _extraer_desglose_cammesa(
    palabras: list[dict],
) -> tuple[
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
    float | None,
]:
    """Extrae potencia, adicionales, transporte, otros cargos, neto, total e impuestos."""

    def fila(top: float, tolerancia: float = 1.5) -> list[dict]:
        return sorted(
            (p for p in palabras if abs(p["top"] - top) <= tolerancia),
            key=lambda p: p["x0"],
        )

    pot_kw, imp_pot = _extraer_potencia_mem(palabras, fila)

    adic_lbl, imp_adic, transp_lbl, imp_transp = (
        _extraer_adicionales_transporte(palabras, fila)
    )

    imp_otros = None
    if adic_lbl is not None and transp_lbl is not None:
        imp_otros = _extraer_otros_cargos_mem(
            palabras,
            adic_lbl["top"],
            transp_lbl["top"],
        )

    top_transp = transp_lbl["top"] if transp_lbl is not None else None
    imp_neto, imp_total, imp_impuestos = _extraer_neto_total_impuestos(
        palabras,
        fila,
        top_transp,
    )

    if imp_total is None:
        raise FacturaDistribuidoraIlegibleError(
            "No se pudo extraer el importe total de la liquidación CAMMESA."
        )

    return (
        pot_kw,
        imp_pot,
        imp_adic,
        imp_transp,
        imp_otros,
        imp_neto,
        imp_total,
        imp_impuestos,
    )
