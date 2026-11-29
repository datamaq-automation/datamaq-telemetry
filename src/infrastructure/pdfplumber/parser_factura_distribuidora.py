"""src/infrastructure/pdfplumber/parser_factura_distribuidora.py.

Implementaciones de ParserFacturaDistribuidoraPort con la librería `pdfplumber` (pure-Python,
sin binarios de sistema). Ver `specs/factura-distribuidora.md` §2.1/§2.2 para la justificación
de la elección y el detalle del caso real (UPP: potencia de EdeLAP, energía de CAMMESA).

Nota de diseño (sesión 2026-09-24, segunda pasada): se verificaron 3 facturas reales —dos de
EdeLAP (períodos 2023-12 y 2024-11, mismo cliente) y una de CAMMESA (período 2024-01)— leyendo
su `page.extract_text()`. El layout tabular de ambos proveedores llega entreverado en texto
plano (columnas de filas distintas quedan pegadas), pero las ETIQUETAS que ancla cada campo
son estables entre facturas del mismo proveedor (confirmado comparando las dos de EdeLAP: mismo
orden de secciones, mismos textos fijos). Por eso cada parser de abajo usa regex ancladas a esas
etiquetas sobre el texto plano, no heurísticas de posición (`extract_words()`): con evidencia de
solo un ejemplar de CAMMESA y dos de EdeLAP no hay manera de distinguir con confianza qué parte
de un layout de coordenadas sería estable entre facturas sin ver más muestras, así que una
heurística de posición hoy sería tan frágil como esta y más difícil de auditar a mano. Si una
factura futura rompe alguna de estas regex, el error es legible (`FacturaDistribuidoraIlegibleError`
con el campo que faltó), no un fallo silencioso.
"""

import re
from dataclasses import dataclass
from io import BytesIO

import pdfplumber
from pdfminer.pdfexceptions import PDFException
from pdfminer.psexceptions import PSException
from pdfplumber.utils.exceptions import PdfminerException

from src.domain.sge.entities import FacturaDistribuidora
from src.domain.sge.ports import ParserFacturaDistribuidoraPort
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber.formatos_factura import (
    _dias_facturados,
    _numero_ar,
    _numero_coma,
    _numero_entero,
    _numero_factura,
    _numero_kw,
    _periodo,
)

_DISTRIBUIDORAS_CONOCIDAS = {
    "EMPRESA DISTRIBUIDORA LA PLATA": "EDELAP",
    "EMPRESA DISTRIBUIDORA Y COMERCIALIZADORA NORTE": "EDENOR",
    "EMPRESA DISTRIBUIDORA SUR": "EDESUR",
}


# Errores que significan "este PDF no se puede leer": pdfplumber envuelve los de pdfminer en PdfminerException
# (la causa original es, p. ej., PDFSyntaxError), y OSError cubre archivo inexistente o sin permisos.
# TimeoutError hereda de OSError: se re-lanza sin envolver, porque un timeout de ejecución no es un PDF ilegible (#457).
_ERRORES_DE_LECTURA_PDF = (PdfminerException, PDFException, PSException, OSError)


def _leer_paginas(abrir_pdf, descripcion: str) -> list[str]:
    try:
        with abrir_pdf() as pdf:
            return [pagina.extract_text() or "" for pagina in pdf.pages]
    except TimeoutError:
        raise
    except _ERRORES_DE_LECTURA_PDF as e:
        raise FacturaDistribuidoraIlegibleError(f"No se pudo abrir o leer {descripcion}: {e}") from e


def _extraer_texto(ruta_pdf: str) -> str:
    return "\n".join(_leer_paginas(lambda: pdfplumber.open(ruta_pdf), f"el PDF '{ruta_pdf}'"))


def _extraer_texto_desde_bytes(contenido_pdf: bytes) -> str:
    """Extrae el texto nativo de un PDF recibido en memoria, sin escribirlo en disco.

    Devuelve un texto vacío si el PDF no tiene capa de texto (por ejemplo, un escaneo): decidir qué hacer en ese
    caso, como recurrir al OCR, le corresponde a quien llama. Lanza `FacturaDistribuidoraIlegibleError` si los
    bytes están vacíos o el PDF no se puede abrir.
    """
    if not contenido_pdf:
        raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")

    paginas = _leer_paginas(lambda: pdfplumber.open(BytesIO(contenido_pdf)), "el PDF recibido")
    return "\n".join(paginas)


def _normalizar_distribuidora(texto: str) -> str:
    texto_norm = texto.upper()
    for clave, sigla in _DISTRIBUIDORAS_CONOCIDAS.items():
        if clave in texto_norm:
            return sigla
    return "DESCONOCIDA"


# Fila de lectura de energía del bloque "Lecturas": medidor · concepto · lectura anterior · actual ·
# constante · consumo · marca. `extract_text()` pega a continuación la columna de cargos de OTRO
# renglón (la fila de reactiva punta trae el cargo de valle), así que se lee solo hasta la marca.
_RE_FILA_ENERGIA = re.compile(
    r"^\d+ Energia (activa|reactiva) (punta|resto|valle) \d+ \d+ [\d.]+ (\d+) (\S+)(?: |$)", re.IGNORECASE
)
_RE_TOTAL_ENERGIA = re.compile(r"Total de energ[ií]a activa:\s*(\d+)\s*KWh")
_FRANJAS = ("punta", "resto", "valle")


@dataclass(frozen=True)
class _EnergiaRegistrada:
    punta_kwh: float | None = None
    resto_kwh: float | None = None
    valle_kwh: float | None = None
    total_kwh: float | None = None
    reactiva_punta_kvarh: float | None = None
    reactiva_resto_kvarh: float | None = None
    reactiva_valle_kvarh: float | None = None


def _energia_registrada(texto: str, ruta_pdf: str) -> _EnergiaRegistrada:
    """Energía activa y reactiva registradas por el medidor de la distribuidora, por franja.

    No es energía facturada (decisión 2026-09-28, D1): la vende CAMMESA. Las filas repetidas (cambio
    de medidor, 2024-02, una con consumo 0) se suman, porque la energía se acumula. La activa se
    cruza contra el "Total de energía activa" impreso (D6). Cualquier fila que no se entienda es un
    error: no se adivina. Sin filas ni total, la factura no informa el dato y todo queda en None.
    """
    suma: dict[tuple[str, str], float] = {}
    for linea in texto.splitlines():
        if not re.match(r"^\d+ Energia ", linea):
            continue
        fila = _RE_FILA_ENERGIA.match(linea)
        if fila is None:
            raise FacturaDistribuidoraIlegibleError(f"Fila de lectura de energía ilegible en '{ruta_pdf}': '{linea}'")
        tipo, franja, consumo, marca = fila.group(1).lower(), fila.group(2).lower(), fila.group(3), fila.group(4)
        if marca != "R":
            raise FacturaDistribuidoraIlegibleError(
                f"Marca de lectura '{marca}' (se esperaba 'R', lectura real) en '{ruta_pdf}': '{linea}'"
            )
        suma[(tipo, franja)] = suma.get((tipo, franja), 0.0) + _numero_entero(consumo, "Consumo de energía")

    totales = {_numero_entero(t, "Total de energía activa") for t in _RE_TOTAL_ENERGIA.findall(texto)}
    if not suma and not totales:
        return _EnergiaRegistrada()
    if len(totales) != 1:
        raise FacturaDistribuidoraIlegibleError(
            f"'{ruta_pdf}' no trae un único 'Total de energía activa' para cruzar la energía registrada: {sorted(totales)}."
        )
    total = totales.pop()
    for tipo in ("activa", "reactiva"):
        faltan = [f for f in _FRANJAS if (tipo, f) not in suma]
        if faltan and (tipo == "activa" or len(faltan) < len(_FRANJAS)):
            raise FacturaDistribuidoraIlegibleError(
                f"Faltan filas de energía {tipo} ({', '.join(faltan)}) del bloque Lecturas en '{ruta_pdf}'."
            )
    punta, resto, valle = (suma[("activa", f)] for f in _FRANJAS)
    if punta + resto + valle != total:
        raise FacturaDistribuidoraIlegibleError(
            f"En '{ruta_pdf}' punta + resto + valle = {punta + resto + valle:.0f} kWh no coincide con el "
            f"'Total de energía activa' impreso ({total:.0f} kWh)."
        )
    return _EnergiaRegistrada(
        punta_kwh=punta,
        resto_kwh=resto,
        valle_kwh=valle,
        total_kwh=total,
        reactiva_punta_kvarh=suma.get(("reactiva", "punta")),
        reactiva_resto_kvarh=suma.get(("reactiva", "resto")),
        reactiva_valle_kvarh=suma.get(("reactiva", "valle")),
    )


# Los tres subtotales impresos de una factura EdeLAP. Se comparten con `coherencia_factura` para no repetir los regex.
_RE_SUBTOTAL_NETO = re.compile(r"SUBTOTAL POR SERVICIO ELECTRICO\s*([\d.]+,\d{2})")
_RE_SUBTOTAL_IMPUESTOS = re.compile(r"SUBTOTAL IMPUESTOS\s*([\d.]+,\d{2})")
_RE_SUBTOTAL_EXENTOS = re.compile(r"SUBTOTAL CARGOS VARIOS EXENTOS\s*([\d.]+,\d{2})")


def _extraer_importes_edelap(texto: str) -> tuple[float, float | None, float | None]:
    """Extrae importe de potencia, subtotal neto e importe total de impuestos/tasas."""
    importes_potencia = re.findall(
        r"(?:Potencia (?:Fuera de )?Pico por Transporte|Exceso de Potencia (?:en|Fuera de) Pico Transporte)"
        r"\s*\d+kW\s*\*[\d.,]+\s*\$/kW\s*([\d.]+,\d{2})",
        texto,
    )
    importe_potencia = sum(_numero_ar(m) for m in importes_potencia)

    subtotal_neto_m = _RE_SUBTOTAL_NETO.search(texto)
    importe_neto = _numero_ar(subtotal_neto_m.group(1)) if subtotal_neto_m else None

    subtotal_impuestos_m = _RE_SUBTOTAL_IMPUESTOS.search(texto)
    cargos_exentos_m = _RE_SUBTOTAL_EXENTOS.search(texto)
    importe_impuestos: float | None = None
    if subtotal_impuestos_m:
        imp = _numero_ar(subtotal_impuestos_m.group(1))
        ex = _numero_ar(cargos_exentos_m.group(1)) if cargos_exentos_m else 0.0
        importe_impuestos = imp + ex

    return importe_potencia, importe_neto, importe_impuestos


class ParserFacturaPotenciaEdelap(ParserFacturaDistribuidoraPort):
    """Extrae los campos de POTENCIA de una factura de EdeLAP (tarifa T5M12, Media Tensión).

    Produce siempre `tipo_dato="potencia"`: la potencia y, si la factura la informa, la energía
    registrada por el medidor (`energia_registrada_*`, `energia_reactiva_*`). Nunca energía
    facturada (`energia_activa_*` en `None`): la de UPP la factura CAMMESA en un documento aparte
    (`ParserFacturaEnergiaCammesa`). Decisión 2026-09-28, D1 a D3.
    """

    def parsear(self, ruta_pdf: str, planta_id: str) -> FacturaDistribuidora:
        texto = _extraer_texto(ruta_pdf)

        periodo_m = re.search(r"Per[ií]odo:\s*\n?\s*(\d{4})(\d{2})\s+N[ºo°]\s*de\s*factura", texto)
        contratadas_m = re.search(r"Transporte Punta:\s*([\d.]+)\s*Transporte Fuera Punta:\s*([\d.]+)", texto)

        if periodo_m is None or contratadas_m is None:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudieron extraer los campos obligatorios (período o potencia contratada) "
                f"de '{ruta_pdf}' con el parser de EdeLAP."
            )

        periodo = _periodo(periodo_m.group(1), periodo_m.group(2))
        contratada_punta = _numero_kw(contratadas_m.group(1), "Potencia contratada punta")
        contratada_fp = _numero_kw(contratadas_m.group(2), "Potencia contratada fuera de punta")

        # Demanda registrada por el medidor ("241609298 Potencia punta 605 583 1.800 1049 R"): es la
        # medición, no un derivado de contratada + exceso (que pondría la contratada en un mes sin
        # exceso, ej. 2024-02 con 508 kW). Un cambio de medidor duplica la línea con 0, por eso el
        # máximo. Fuera de punta = máx(resto, valle), verificado contra las 11 facturas con exceso.
        registrada: dict[str, float] = {}
        for franja, valor in re.findall(r"Potencia (punta|resto|valle) \d+ \d+ [\d.]+ (\d+) R", texto):
            registrada[franja] = max(registrada.get(franja, 0.0), _numero_entero(valor, "Potencia registrada"))
        if "punta" not in registrada or not {"resto", "valle"} & registrada.keys():
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudo extraer la demanda de potencia registrada (punta, resto, valle) de '{ruta_pdf}'."
            )
        adquirida_punta = registrada["punta"]
        adquirida_fp = max(registrada.get("resto", 0.0), registrada.get("valle", 0.0))

        numero_factura = re.search(r"N[ºo°]\s*de\s*factura:\s*([\d-]+)", texto)
        tarifa = re.search(r"Tipo de tarifa:\s*([A-Z0-9]+)", texto)
        dias = re.search(r"D[ií]as:\s*(\d+)", texto)

        importe_potencia, importe_neto, importe_impuestos = _extraer_importes_edelap(texto)

        # El PDF real trae "Vencimientos Recargo\n1º 10/12/2024 21.031.736,78" (verificado con las
        # 11 facturas de UPP 2023-12..2024-11); se tolera también el "1º2º" pegado en la cabecera.
        vencimiento_m = re.search(
            r"Vencimientos Recargo\s*1[ºo°]\s*(?:2[ºo°]\s*)?\d{2}/\d{2}/\d{4}\s+([\d.]+,\d{2})", texto
        )
        if vencimiento_m is None:
            # #180: un total no hallado jamás se completa con 0.0: falla fuerte y se corrige el parser/PDF.
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudo extraer el total a pagar (Vencimientos Recargo) de '{ruta_pdf}' con el parser de EdeLAP."
            )
        importe_total = _numero_ar(vencimiento_m.group(1), "Total a pagar")
        energia = _energia_registrada(texto, ruta_pdf)

        return FacturaDistribuidora(
            id=f"{planta_id}-{periodo}-potencia",
            planta_id=planta_id,
            periodo=periodo,
            proveedor=_normalizar_distribuidora(texto),
            tipo_dato="potencia",
            numero_factura=_numero_factura(numero_factura.group(1)) if numero_factura else "",
            importe_total_ars=importe_total,
            tarifa=tarifa.group(1) if tarifa else None,
            dias_facturados=_dias_facturados(dias.group(1)) if dias else None,
            potencia_contratada_punta_kw=contratada_punta,
            potencia_contratada_fuera_punta_kw=contratada_fp,
            potencia_adquirida_punta_kw=adquirida_punta,
            potencia_adquirida_fuera_punta_kw=adquirida_fp,
            importe_potencia_ars=importe_potencia,
            importe_neto_ars=importe_neto,
            importe_impuestos_ars=importe_impuestos,
            energia_registrada_punta_kwh=energia.punta_kwh,
            energia_registrada_resto_kwh=energia.resto_kwh,
            energia_registrada_valle_kwh=energia.valle_kwh,
            energia_registrada_total_kwh=energia.total_kwh,
            energia_reactiva_punta_kvarh=energia.reactiva_punta_kvarh,
            energia_reactiva_resto_kvarh=energia.reactiva_resto_kvarh,
            energia_reactiva_valle_kvarh=energia.reactiva_valle_kvarh,
            fuente_archivo=ruta_pdf.rsplit("/", 1)[-1],
        )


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


def _palabras_primera_pagina(ruta_pdf: str) -> list[dict]:
    """Palabras con posición de la primera página. Un PDF sin páginas es ilegible (#457)."""
    try:
        with pdfplumber.open(ruta_pdf) as pdf:
            if not pdf.pages:
                raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")
            return pdf.pages[0].extract_words()
    except TimeoutError:
        raise
    except _ERRORES_DE_LECTURA_PDF as e:
        raise FacturaDistribuidoraIlegibleError(f"No se pudo abrir o leer el PDF '{ruta_pdf}': {e}") from e


class ParserFacturaEnergiaCammesa(ParserFacturaDistribuidoraPort):
    """Extrae los campos de ENERGÍA y DESGLOSE REGULATORIO de una factura de CAMMESA (MEM).

    CAMMESA factura al Gran Usuario (GUMA / GUME) el abastecimiento de energía eléctrica mayorista:
    - Energía demandada (MWh x 1000 -> kWh) y su subtotal monómico spot puro.
    - Cargos de potencia MEM (MW x 1000 -> kW) y su subtotal.
    - Cargos adicionales del MEM (reserva fría, generación forzada, servicios auxiliares).
    - Subtotal cargos por transporte (SADI / troncal).
    - Otros cargos (MATER Res. 281 E/17, actividad de mercado, mora).
    - Subtotal neto de liquidación (base imponible).
    - Impuestos (IVA 27%, IVA percepción 3%, FNEE Ley 24065).
    - Importe total de la liquidación.
    """

    def parsear(self, ruta_pdf: str, planta_id: str) -> FacturaDistribuidora:
        palabras = _palabras_primera_pagina(ruta_pdf)

        def _fila(top: float, tolerancia: float = 1.5) -> list[dict]:
            return sorted((p for p in palabras if abs(p["top"] - top) <= tolerancia), key=lambda p: p["x0"])

        periodo_label = next((p for p in palabras if p["text"] == "Periodo"), None)
        energia_label = next((p for p in palabras if p["text"] == "Demandada"), None)
        subtotal_energia_label = next(
            (p for p in palabras if p["text"] == "DEMANDADA" and any(q["text"] == "SUBTOTAL" for q in _fila(p["top"]))),
            None,
        )

        if periodo_label is None or energia_label is None or subtotal_energia_label is None:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudieron ubicar las etiquetas obligatorias (Periodo, Energía Demandada) "
                f"de '{ruta_pdf}' con el parser de CAMMESA."
            )

        fechas = [p for p in _fila(periodo_label["top"]) if re.fullmatch(r"\d{2}/\d{2}/\d{4}", p["text"])]
        cantidad_energia = next((p for p in _fila(energia_label["top"]) if _RE_CANTIDAD_MWH.match(p["text"])), None)
        importe_energia = next(
            (p for p in reversed(_fila(subtotal_energia_label["top"])) if _RE_MONEDA_AR.match(p["text"])), None
        )
        numero_factura = next((p for p in palabras if _RE_NUMERO_FACTURA_CAMMESA.match(p["text"])), None)

        if fechas is None or len(fechas) < 2 or cantidad_energia is None or importe_energia is None:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudieron extraer los valores obligatorios (período o energía demandada) "
                f"de '{ruta_pdf}' con el parser de CAMMESA."
            )

        _, mes, anio = fechas[-1]["text"].split("/")
        periodo = f"{anio}-{mes}"
        energia_total_kwh = _numero_coma(cantidad_energia["text"]) * 1000

        pot_kw, imp_pot = _extraer_potencia_mem(palabras, _fila)
        adic_lbl, imp_adic, transp_lbl, imp_transp = _extraer_adicionales_transporte(palabras, _fila)

        imp_otros: float | None = None
        if adic_lbl is not None and transp_lbl is not None:
            imp_otros = _extraer_otros_cargos_mem(palabras, adic_lbl["top"], transp_lbl["top"])

        top_transp = transp_lbl["top"] if transp_lbl is not None else None
        imp_neto, imp_total, imp_impuestos = _extraer_neto_total_impuestos(palabras, _fila, top_transp)
        if imp_total is None:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudo extraer el importe total de la liquidación de '{ruta_pdf}' con el parser de CAMMESA."
            )

        return FacturaDistribuidora(
            id=f"{planta_id}-{periodo}-energia",
            planta_id=planta_id,
            periodo=periodo,
            proveedor="CAMMESA",
            tipo_dato="energia",
            numero_factura=numero_factura["text"] if numero_factura else "",
            importe_total_ars=imp_total,
            energia_activa_total_kwh=energia_total_kwh,
            importe_energia_ars=_numero_ar(importe_energia["text"]),
            potencia_adquirida_mem_kw=pot_kw,
            importe_potencia_mem_ars=imp_pot,
            importe_adicionales_mem_ars=imp_adic,
            importe_transporte_mem_ars=imp_transp,
            importe_otros_cargos_mem_ars=imp_otros,
            importe_neto_ars=imp_neto,
            importe_impuestos_ars=imp_impuestos,
            fuente_archivo=ruta_pdf.rsplit("/", 1)[-1],
        )
