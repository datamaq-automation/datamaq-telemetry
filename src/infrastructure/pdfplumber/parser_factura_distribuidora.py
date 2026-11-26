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
from pathlib import Path

import pdfplumber

from src.domain.sge.entities import FacturaDistribuidora
from src.domain.sge.ports import ParserFacturaDistribuidoraPort
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber.cammesa_helpers import (
    _extraer_datos_principales_cammesa,
    _extraer_desglose_cammesa,
    _numero_ar,
)

_DISTRIBUIDORAS_CONOCIDAS = {
    "EMPRESA DISTRIBUIDORA LA PLATA": "EDELAP",
    "EMPRESA DISTRIBUIDORA Y COMERCIALIZADORA NORTE": "EDENOR",
    "EMPRESA DISTRIBUIDORA SUR": "EDESUR",
}






def _numero_kw(texto: str) -> float:
    """Convierte una magnitud de kWh/kW: la factura de EdeLAP las trae con '.' decimal simple
    ('800.000' = 800.0 kW), no con el formato AR de miles que sí usan los importes en $."""
    return float(texto.strip())


def _extraer_texto(ruta_pdf: str) -> str:
    try:
        with pdfplumber.open(ruta_pdf) as pdf:
            paginas = [pagina.extract_text() or "" for pagina in pdf.pages]
    except Exception as e:
        raise FacturaDistribuidoraIlegibleError(f"No se pudo abrir o leer el PDF '{ruta_pdf}': {e}") from e
    return "\n".join(paginas)


def _extraer_texto_desde_bytes(contenido_pdf: bytes) -> str:
    """Extrae el texto nativo de un PDF recibido en memoria, sin escribirlo en disco.

    Devuelve un texto vacío si el PDF no tiene capa de texto (por ejemplo, un escaneo): decidir qué hacer en ese
    caso, como recurrir al OCR, le corresponde a quien llama. Lanza `FacturaDistribuidoraIlegibleError` si los
    bytes están vacíos o el PDF no se puede abrir.
    """
    if not contenido_pdf:
        raise FacturaDistribuidoraIlegibleError("El archivo PDF está vacío.")

    try:
        with pdfplumber.open(BytesIO(contenido_pdf)) as pdf:
            paginas = [pagina.extract_text() or "" for pagina in pdf.pages]
    except Exception as e:
        raise FacturaDistribuidoraIlegibleError(f"No se pudo abrir o leer el PDF recibido: {e}") from e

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
    r"^\s*\d+\s*[|\[]?\s*Energia\s+"
    r"(activa|reactiva)\s+(punta|resto|valle)\s+"
    r"\d+\s+\d+\s*[|Í]?[|]?\s*\d+\.\d+1?\s*(\d+)\s*(R)",
    re.IGNORECASE,
)
_RE_TOTAL_ENERGIA = re.compile(r"Total de energ[i\u00ed]a activa:\s*(\d+)\s*KWh")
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
        if not re.match(r"^\s*\d+\s*[|\[]?\s*Energia\s+", linea, re.IGNORECASE):
            continue
        fila = _RE_FILA_ENERGIA.match(linea)
        if fila is None:
            raise FacturaDistribuidoraIlegibleError(f"Fila de lectura de energía ilegible en '{ruta_pdf}': '{linea}'")
        tipo, franja, consumo, marca = fila.group(1).lower(), fila.group(2).lower(), fila.group(3), fila.group(4)
        if marca != "R":
            raise FacturaDistribuidoraIlegibleError(
                f"Marca de lectura '{marca}' (se esperaba 'R', lectura real) en '{ruta_pdf}': '{linea}'"
            )
        suma[(tipo, franja)] = suma.get((tipo, franja), 0.0) + float(consumo)

    totales = {float(t) for t in _RE_TOTAL_ENERGIA.findall(texto)}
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
        r"(?:Potencia (?:Fuera de )?Pico por Transporte|(?:Exceso de )?Potencia en Pico Transporte|Exceso de Potencia Fuera de Pico Transporte)"
        r"\s*\d+kW\s*\*[\d.,]+\s*[$S]/[kK][wW]\s*([\d.]+,\d{2})",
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
        """Mantiene la interfaz original para procesar PDFs con texto nativo."""
        texto = _extraer_texto(ruta_pdf)
        return self.parsear_texto(texto, ruta_pdf, planta_id)

    def parsear_texto(
        self,
        texto: str,
        ruta_pdf: str,
        planta_id: str,
    ) -> FacturaDistribuidora:
        """Procesa el texto de una factura EdeLAP, sea nativo u obtenido por OCR."""
        periodo_m = re.search(r"Per[i\u00ed]odo:\s*(\d{4})(\d{2})\s+N(?:\u00ba|[oO])\s*de\s*factura:\s*[\d-]+", texto)
        contratadas_m = re.search(r"Transporte Punta:\s*([\d.]+)\s*Transporte Fuera Punta:\s*([\d.]+)", texto)
        if periodo_m is None or contratadas_m is None:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudieron extraer los campos obligatorios (período o potencia contratada) "
                f"de '{ruta_pdf}' con el parser de EdeLAP."
            )
        periodo = f"{periodo_m.group(1)}-{periodo_m.group(2)}"
        contratada_punta = _numero_kw(contratadas_m.group(1))
        contratada_fp = _numero_kw(contratadas_m.group(2))
        registrada: dict[str, float] = {}
        for franja, valor in re.findall(r"Potencia\s+(punta|resto|valle)\s+\d+\s+\d+\s*\|?\s+[\d.]+\s*\|?\s*(\d+)\s*R\b", texto, re.IGNORECASE):
            registrada[franja] = max(registrada.get(franja, 0.0), float(valor))
        if "punta" not in registrada or not {"resto", "valle"} & registrada.keys():
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudo extraer la demanda de potencia registrada (punta, resto, valle) de '{ruta_pdf}'."
            )
        adquirida_punta = registrada["punta"]
        adquirida_fp = max(registrada.get("resto", 0.0), registrada.get("valle", 0.0))
        numero_factura = re.search(r"N[ºoO°]\s*de\s*factura:\s*([\d-]+)", texto)
        tarifa = re.search(r"Tipo de tarifa:\s*([A-Z0-9]+)", texto)
        dias = re.search(r"D[ií]as:\s*(\d+)", texto)
        importe_potencia, importe_neto, importe_impuestos = _extraer_importes_edelap(texto)
        vencimiento_m = re.search(
            r"^\s*1[ºoO°%]\s*\d{2}/\d{2}/\d{4}\s+([\d.]+,\d{2})",
            texto,
            re.MULTILINE,
        )
        if vencimiento_m is None:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudo extraer el total a pagar (Vencimientos Recargo) de '{ruta_pdf}' con el parser de EdeLAP."
            )
        importe_total = _numero_ar(vencimiento_m.group(1))
        energia = _energia_registrada(texto, ruta_pdf)
        return FacturaDistribuidora(
            id=f"{planta_id}-{periodo}-potencia",
            planta_id=planta_id,
            periodo=periodo,
            proveedor=_normalizar_distribuidora(texto),
            tipo_dato="potencia",
            numero_factura=numero_factura.group(1) if numero_factura else "",
            importe_total_ars=importe_total,
            tarifa=tarifa.group(1) if tarifa else None,
            dias_facturados=int(dias.group(1)) if dias else None,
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
            fuente_archivo=Path(ruta_pdf).name,
        )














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
        """Mantiene la interfaz original para PDFs con texto nativo."""
        try:
            with pdfplumber.open(ruta_pdf) as pdf:
                palabras = pdf.pages[0].extract_words()
        except Exception as e:
            raise FacturaDistribuidoraIlegibleError(
                f"No se pudo abrir o leer el PDF '{ruta_pdf}': {e}"
            ) from e

        return self.parsear_palabras(palabras, ruta_pdf, planta_id)

    def parsear_palabras(
        self,
        palabras: list[dict],
        ruta_pdf: str,
        planta_id: str,
    ) -> FacturaDistribuidora:
        """Procesa palabras posicionadas de CAMMESA, nativas u obtenidas por OCR."""
        periodo, energia_kwh, importe_energia, numero_factura = (
            _extraer_datos_principales_cammesa(palabras, ruta_pdf)
        )
        (
            pot_kw,
            imp_pot,
            imp_adic,
            imp_transp,
            imp_otros,
            imp_neto,
            imp_total,
            imp_impuestos,
        ) = _extraer_desglose_cammesa(palabras)

        return FacturaDistribuidora(
            id=f"{planta_id}-{periodo}-energia",
            planta_id=planta_id,
            periodo=periodo,
            proveedor="CAMMESA",
            tipo_dato="energia",
            numero_factura=numero_factura,
            importe_total_ars=imp_total,
            energia_activa_total_kwh=energia_kwh,
            importe_energia_ars=importe_energia,
            potencia_adquirida_mem_kw=pot_kw,
            importe_potencia_mem_ars=imp_pot,
            importe_adicionales_mem_ars=imp_adic,
            importe_transporte_mem_ars=imp_transp,
            importe_otros_cargos_mem_ars=imp_otros,
            importe_neto_ars=imp_neto,
            importe_impuestos_ars=imp_impuestos,
            fuente_archivo=Path(ruta_pdf).name,
        )
