import re

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    _energia_registrada,
    _extraer_texto_desde_bytes,
    _normalizar_distribuidora,
    _numero_ar,
    _numero_kw,
)


class ExtractorFacturaEnMemoria:
    """Extrae datos de facturas EDELAP desde bytes, sin persistencia."""

    def extraer(self, contenido_pdf: bytes) -> FacturaParseadaDTO:
        texto = _extraer_texto_desde_bytes(contenido_pdf)
        distribuidora = _normalizar_distribuidora(texto)

        if distribuidora != "EDELAP":
            raise FacturaDistribuidoraIlegibleError(
                f"Distribuidora no soportada por el extractor en memoria: {distribuidora}."
            )

        periodo_m = re.search(
            r"Per[ií]odo:\s*\n?\s*(\d{4})(\d{2})\s+N[ºo°]\s*de\s*factura",
            texto,
        )
        contratadas_m = re.search(
            r"Transporte Punta:\s*([\d.]+)\s*Transporte Fuera Punta:\s*([\d.]+)",
            texto,
        )

        if periodo_m is None or contratadas_m is None:
            raise FacturaDistribuidoraIlegibleError(
                "No se pudieron extraer el período o las potencias contratadas de la factura EDELAP."
            )

        periodo = f"{periodo_m.group(1)}-{periodo_m.group(2)}"
        contratada_punta = _numero_kw(contratadas_m.group(1))
        contratada_fp = _numero_kw(contratadas_m.group(2))

        registrada: dict[str, float] = {}
        for franja, valor in re.findall(
            r"Potencia (punta|resto|valle) \d+ \d+ [\d.]+ (\d+) R",
            texto,
        ):
            registrada[franja] = max(
                registrada.get(franja, 0.0),
                float(valor),
            )

        if "punta" not in registrada or not {"resto", "valle"} & registrada.keys():
            raise FacturaDistribuidoraIlegibleError(
                "No se pudo extraer la demanda de potencia registrada de la factura EDELAP."
            )

        adquirida_punta = registrada["punta"]
        adquirida_fp = max(
            registrada.get("resto", 0.0),
            registrada.get("valle", 0.0),
        )

        numero_factura = re.search(
            r"N[ºo°]\s*de\s*factura:\s*([\d-]+)",
            texto,
        )
        tarifa = re.search(r"Tipo de tarifa:\s*([A-Z0-9]+)", texto)
        dias = re.search(r"D[ií]as:\s*(\d+)", texto)

        vencimiento_m = re.search(
            r"Vencimientos Recargo\s*1[ºo°]\s*(?:2[ºo°]\s*)?\d{2}/\d{2}/\d{4}\s+([\d.]+,\d{2})",
            texto,
        )

        if vencimiento_m is None:
            raise FacturaDistribuidoraIlegibleError("No se pudo extraer el total a pagar de la factura EDELAP.")

        importe_total = _numero_ar(vencimiento_m.group(1))
        energia = _energia_registrada(texto, "PDF recibido en memoria")

        return FacturaParseadaDTO(
            distribuidora=distribuidora,
            periodo=periodo,
            numero_factura=numero_factura.group(1) if numero_factura else None,
            tarifa=tarifa.group(1) if tarifa else None,
            dias_facturados=int(dias.group(1)) if dias else None,
            potencia_contratada_punta_kw=contratada_punta,
            potencia_contratada_fuera_punta_kw=contratada_fp,
            potencia_registrada_punta_kw=adquirida_punta,
            potencia_registrada_fuera_punta_kw=adquirida_fp,
            energia_registrada_activa_kwh=energia.total_kwh,
            energia_registrada_reactiva_punta_kvarh=energia.reactiva_punta_kvarh,
            energia_registrada_reactiva_resto_kvarh=energia.reactiva_resto_kvarh,
            energia_registrada_reactiva_valle_kvarh=energia.reactiva_valle_kvarh,
            total_a_pagar_ars=importe_total,
        )
