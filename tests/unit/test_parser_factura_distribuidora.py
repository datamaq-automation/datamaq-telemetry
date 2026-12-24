"""tests/unit/test_parser_factura_distribuidora.py — Parsers reales de facturas PDF con pdfplumber.

Los fixtures de EdeLAP (`tests/helpers/facturas.py`) respetan el orden de líneas de `pdfplumber.page.extract_text()` en
una factura, con datos inventados. El orden importa: una reconstrucción a mano, con otro orden, hizo pasar una regex de
vencimiento que fallaba con los PDF (`importe_total_ars` salía 0.0). Los de CAMMESA son parciales, por coordenadas, y
también tienen datos inventados.
"""

import re

import pytest
from reportlab.pdfgen import canvas

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber.parser_factura_distribuidora import (
    ParserFacturaEnergiaCammesa,
    ParserFacturaPotenciaEdelap,
)
from tests.helpers.facturas import LINEAS_EDELAP_202312, LINEAS_EDELAP_202402, LINEAS_EDELAP_202411

PLANTA_ID = "c64fd625-0037-4caa-b68a-800e8e0ee548"

# CAMMESA: (texto, x, top), con las posiciones comprobadas con `page.extract_words()` en facturas de dos clientes y valores
# inventados. El parser necesita palabras separadas por posición, no texto lineal (ver ParserFacturaEnergiaCammesa). `top`
# es la distancia al borde superior de la página, igual que en pdfplumber. Solo están las etiquetas y valores que el
# parser usa como ancla.
PALABRAS_CAMMESA_BETA_202401 = [
    ("0057-00012401", 430, 67),
    ("Periodo", 100, 197),
    ("01/01/2024", 250, 197),
    ("31/01/2024", 400, 197),
    ("329,580", 50, 285),
    ("MWh", 150, 285),
    ("Energía", 250, 285),
    ("Demandada", 350, 285),
    ("SUBTOTAL", 50, 296),
    ("ENERGÍA", 200, 296),
    ("DEMANDADA", 320, 296),
    ("1.356.376", 480, 296),
    ("TOTAL", 100, 550),
    ("22.217.698,45", 350, 551),
]

# Otro cliente y otro período: el parser no puede quedar pegado al primer ejemplo.
PALABRAS_CAMMESA_GAMMA_202408 = [
    ("0057-00012408", 430, 67),
    ("Periodo", 100, 197),
    ("01/08/2024", 250, 197),
    ("31/08/2024", 400, 197),
    ("38,520", 50, 285),
    ("MWh", 150, 285),
    ("Energía", 250, 285),
    ("Demandada", 350, 285),
    ("SUBTOTAL", 50, 296),
    ("ENERGÍA", 200, 296),
    ("DEMANDADA", 320, 296),
    ("563.764", 480, 296),
    ("TOTAL", 100, 550),
    ("5.531.415,15", 350, 551),
]


def _generar_pdf_por_palabras(ruta: str, palabras: list[tuple[str, float, float]]) -> None:
    """Dibuja cada palabra en su posición (x, top) — reproduce lo que ve `extract_words()` en una
    factura real, a diferencia de `_generar_pdf` (una línea de texto = una línea del PDF)."""
    alto_pagina = 800
    c = canvas.Canvas(ruta, pagesize=(620, alto_pagina))
    c.setFont("Helvetica", 9)
    for texto, x, top in palabras:
        c.drawString(x, alto_pagina - top, texto)
    c.save()


def _generar_pdf(ruta: str, lineas: list[str]) -> None:
    """Una línea del texto real por línea del PDF — reproduce el mismo `extract_text()` jumbled
    que produce la factura real, no un layout limpio inventado."""
    alto = max(1600, 13 * len(lineas) + 50)
    c = canvas.Canvas(ruta, pagesize=(2200, alto))
    c.setFont("Helvetica", 9)
    y = alto - 50
    for linea in lineas:
        c.drawString(20, y, linea)
        y -= 13
    c.save()


def test_edelap_factura_202411_extrae_campos_reales(tmp_path):
    ruta_pdf = str(tmp_path / "edelap_202411.pdf")
    _generar_pdf(ruta_pdf, LINEAS_EDELAP_202411)

    factura = ParserFacturaPotenciaEdelap().parsear(ruta_pdf, PLANTA_ID)

    assert factura.planta_id == PLANTA_ID
    assert factura.periodo == "2024-11"
    assert factura.proveedor == "EDELAP"
    assert factura.tipo_dato == "potencia"
    assert factura.numero_factura == "0020-00012411"
    assert factura.tarifa == "T5M12"
    assert factura.dias_facturados == 30
    assert factura.energia_activa_punta_kwh is None
    assert factura.energia_facturada_kwh is None
    assert factura.potencia_contratada_punta_kw == pytest.approx(740.0)
    assert factura.potencia_contratada_fuera_punta_kw == pytest.approx(790.0)
    assert factura.potencia_adquirida_punta_kw == pytest.approx(1017.0)
    assert factura.potencia_adquirida_fuera_punta_kw == pytest.approx(1058.0)
    assert factura.potencia_excedida_punta_kw == pytest.approx(277.0)
    assert factura.potencia_excedida_fuera_punta_kw == pytest.approx(268.0)
    # Pico + Fuera de Pico por Transporte + sus dos excesos; los cargos variables son de energía.
    assert factura.importe_potencia_ars == pytest.approx(4765418.7 + 4028633.44 + 2675530.81 + 2050154.71)
    assert factura.importe_energia_ars is None
    assert factura.importe_neto_ars == pytest.approx(15308169.4)
    assert factura.importe_impuestos_ars == pytest.approx(5569494.06)
    assert factura.importe_total_ars == pytest.approx(20877663.46)
    assert (
        factura.importe_neto_ars is not None
        and factura.importe_impuestos_ars is not None
        and factura.importe_neto_ars + factura.importe_impuestos_ars == pytest.approx(factura.importe_total_ars)
    )
    assert factura.fuente_archivo == "edelap_202411.pdf"


def test_edelap_factura_202312_confirma_layout_estable_entre_periodos(tmp_path):
    """Misma planta, período distinto: el contrato (potencia contratada) no cambia, el consumo sí.
    Sirve como señal de que el parser no está hardcodeado a una sola factura."""
    ruta_pdf = str(tmp_path / "edelap_202312.pdf")
    _generar_pdf(ruta_pdf, LINEAS_EDELAP_202312)

    factura = ParserFacturaPotenciaEdelap().parsear(ruta_pdf, PLANTA_ID)

    assert factura.periodo == "2023-12"
    assert factura.numero_factura == "0020-00012312"
    assert factura.dias_facturados == 31
    # Mismo contrato que la factura de 202411 — confirma que la regex no capturó un dato puntual.
    assert factura.potencia_contratada_punta_kw == pytest.approx(740.0)
    assert factura.potencia_contratada_fuera_punta_kw == pytest.approx(790.0)
    assert factura.potencia_adquirida_punta_kw == pytest.approx(1042.0)
    assert factura.potencia_adquirida_fuera_punta_kw == pytest.approx(1033.0)
    assert factura.potencia_excedida_punta_kw == pytest.approx(302.0)
    assert factura.potencia_excedida_fuera_punta_kw == pytest.approx(243.0)
    assert factura.importe_potencia_ars == pytest.approx(1080219.44 + 938685.90 + 661269.77 + 433102.79)
    assert factura.importe_neto_ars == pytest.approx(3783880.35)
    assert factura.importe_impuestos_ars == pytest.approx(1362234.76 + 11000.0)
    assert factura.importe_total_ars == pytest.approx(5157115.11)
    assert (
        factura.importe_neto_ars is not None
        and factura.importe_impuestos_ars is not None
        and factura.importe_neto_ars + factura.importe_impuestos_ars == pytest.approx(factura.importe_total_ars)
    )


def test_edelap_factura_202402_sin_exceso_usa_demanda_registrada(tmp_path):
    """Mes sin exceso: la demanda registrada (493/513 kW) queda por debajo de la contratada. Derivarla
    de contratada + exceso daría 740/790 kW, y exigir los 4 conceptos tarifados rechazaba la factura."""
    ruta_pdf = str(tmp_path / "edelap_202402.pdf")
    _generar_pdf(ruta_pdf, LINEAS_EDELAP_202402)

    factura = ParserFacturaPotenciaEdelap().parsear(ruta_pdf, PLANTA_ID)

    assert factura.periodo == "2024-02"
    assert factura.numero_factura == "0020-00012402"
    assert factura.dias_facturados == 29
    assert factura.potencia_contratada_punta_kw == pytest.approx(740.0)
    assert factura.potencia_contratada_fuera_punta_kw == pytest.approx(790.0)
    assert factura.potencia_adquirida_punta_kw == pytest.approx(493.0)
    # Fuera de punta = máx(resto 513, valle 493).
    assert factura.potencia_adquirida_fuera_punta_kw == pytest.approx(513.0)
    assert factura.potencia_excedida_punta_kw == pytest.approx(0.0)
    assert factura.potencia_excedida_fuera_punta_kw == pytest.approx(0.0)
    # Solo pico + fuera de pico por transporte: ni el interés por mora ni el CTT.
    assert factura.importe_potencia_ars == pytest.approx(1206424.96 + 938685.90)
    assert factura.importe_neto_ars == pytest.approx(3002729.55)
    assert factura.importe_impuestos_ars == pytest.approx(1081012.67 + 28000.0)
    assert factura.importe_total_ars == pytest.approx(4111742.22)
    assert (
        factura.importe_neto_ars is not None
        and factura.importe_impuestos_ars is not None
        and factura.importe_neto_ars + factura.importe_impuestos_ars == pytest.approx(factura.importe_total_ars)
    )


def _registrada(factura) -> tuple:
    return (
        factura.energia_registrada_punta_kwh,
        factura.energia_registrada_resto_kwh,
        factura.energia_registrada_valle_kwh,
        factura.energia_registrada_total_kwh,
    )


def _reactiva(factura) -> tuple:
    return (
        factura.energia_reactiva_punta_kvarh,
        factura.energia_reactiva_resto_kvarh,
        factura.energia_reactiva_valle_kvarh,
    )


def _parsear(tmp_path, lineas: list[str]):
    ruta_pdf = str(tmp_path / "edelap.pdf")
    _generar_pdf(ruta_pdf, lineas)
    return ParserFacturaPotenciaEdelap().parsear(ruta_pdf, PLANTA_ID)


def _variante(lineas: list[str], viejo: str, nuevo: str | None) -> list[str]:
    """Deriva del fixture literal una variante que cambia (o quita, con `nuevo=None`) UN token
    puntual; el resto del texto sigue siendo el real, no se retipea."""
    tocadas = [i for i, linea in enumerate(lineas) if viejo in linea]
    assert len(tocadas) == 1, f"'{viejo}' tiene que estar en una sola línea del fixture"
    i = tocadas[0]
    if nuevo is None:
        return lineas[:i] + lineas[i + 1 :]
    return [*lineas[:i], lineas[i].replace(viejo, nuevo), *lineas[i + 1 :]]


def test_edelap_202411_extrae_la_energia_registrada_sin_energia_facturada(tmp_path):
    """Bloque "Lecturas" del medidor 100000001. `extract_text()` pega en la misma línea la columna
    de cargos de otro renglón (la fila de reactiva punta trae "57744 kWh", el cargo de valle): solo
    se lee hasta la marca "R". Decisión 2026-09-28 D1/D2: nada de esto es energía facturada."""
    factura = _parsear(tmp_path, LINEAS_EDELAP_202411)

    assert _registrada(factura) == (64170.0, 200340.0, 57744.0, 322254.0)
    assert _reactiva(factura) == (28368.0, 82746.0, 20052.0)
    assert factura.energia_facturada_kwh is None
    assert factura.energia_activa_punta_kwh is None
    assert factura.energia_activa_total_kwh is None
    assert factura.importe_energia_ars is None


def test_edelap_202312_extrae_la_energia_registrada(tmp_path):
    factura = _parsear(tmp_path, LINEAS_EDELAP_202312)

    assert _registrada(factura) == (73782.0, 187614.0, 95688.0, 357084.0)
    assert _reactiva(factura) == (35172.0, 94806.0, 39690.0)


def test_edelap_202402_suma_las_filas_duplicadas_por_cambio_de_medidor(tmp_path):
    """2024-02 trae cada fila dos veces (una con consumo 0) y el total impreso dos veces. La
    energía se acumula, así que se suma por franja; la potencia, en cambio, toma el máximo."""
    factura = _parsear(tmp_path, LINEAS_EDELAP_202402)

    assert _registrada(factura) == (45594.0, 108846.0, 54846.0, 209286.0)
    assert _reactiva(factura) == (9648.0, 21006.0, 9684.0)


def test_edelap_marca_de_lectura_distinta_de_r_lanza_ilegible(tmp_path):
    """Una marca que no es "R" (lectura real) puede ser un consumo estimado: no se adivina."""
    lineas = _variante(LINEAS_EDELAP_202411, "18.000 64170 R Cargo", "18.000 64170 E Cargo")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="marca"):
        _parsear(tmp_path, lineas)


def test_edelap_suma_de_franjas_distinta_del_total_impreso_lanza_ilegible(tmp_path):
    """D6: punta + resto + valle tiene que dar el "Total de energía activa" impreso."""
    lineas = _variante(LINEAS_EDELAP_202411, "activa: 322254KWh", "activa: 322255KWh")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="322255"):
        _parsear(tmp_path, lineas)


def test_edelap_sin_una_franja_de_energia_activa_lanza_ilegible(tmp_path):
    lineas = _variante(LINEAS_EDELAP_202411, "100000001 Energia activa valle", None)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="valle"):
        _parsear(tmp_path, lineas)


def test_edelap_fila_de_lectura_de_energia_mal_formada_lanza_ilegible(tmp_path):
    """Sin la constante, la fila no tiene la forma medidor · concepto · anterior · actual ·
    constante · consumo · marca: se rechaza en vez de saltearla."""
    lineas = _variante(LINEAS_EDELAP_202411, "89418 18.000 64170 R", "89418 64170 R")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Energia activa punta"):
        _parsear(tmp_path, lineas)


def test_edelap_factura_que_no_informa_la_energia_deja_los_campos_en_none(tmp_path):
    """D3: la registrada va "si la factura la informa". Sin filas de lectura de energía ni total
    impreso, los campos quedan en None y la potencia se sigue leyendo."""
    lineas = [
        linea
        for linea in LINEAS_EDELAP_202411
        if not linea.startswith("100000001 Energia") and not linea.startswith("Total de energía activa")
    ]

    factura = _parsear(tmp_path, lineas)

    assert _registrada(factura) == (None, None, None, None)
    assert _reactiva(factura) == (None, None, None)
    assert factura.potencia_adquirida_punta_kw == pytest.approx(1017.0)


def test_edelap_total_impreso_sin_filas_de_lectura_lanza_ilegible(tmp_path):
    lineas = [linea for linea in LINEAS_EDELAP_202411 if not linea.startswith("100000001 Energia")]

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        _parsear(tmp_path, lineas)


def test_edelap_factura_sin_campos_obligatorios_lanza_ilegible(tmp_path):
    ruta_pdf = str(tmp_path / "edelap_incompleta.pdf")
    _generar_pdf(ruta_pdf, ["Distribuidora: EDELAP", "Tarifa: T5M12"])

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        ParserFacturaPotenciaEdelap().parsear(ruta_pdf, PLANTA_ID)


def test_edelap_pdf_inexistente_lanza_ilegible(tmp_path):
    with pytest.raises(FacturaDistribuidoraIlegibleError):
        ParserFacturaPotenciaEdelap().parsear(str(tmp_path / "no_existe.pdf"), PLANTA_ID)


def test_cammesa_factura_202401_extrae_campos_reales(tmp_path):
    ruta_pdf = str(tmp_path / "cammesa_202401.pdf")
    _generar_pdf_por_palabras(ruta_pdf, PALABRAS_CAMMESA_BETA_202401)

    factura = ParserFacturaEnergiaCammesa().parsear(ruta_pdf, PLANTA_ID)

    assert factura.planta_id == PLANTA_ID
    assert factura.periodo == "2024-01"
    assert factura.proveedor == "CAMMESA"
    assert factura.tipo_dato == "energia"
    assert factura.numero_factura == "0057-00012401"
    assert factura.energia_activa_total_kwh == pytest.approx(329580.0)
    assert factura.energia_facturada_kwh == pytest.approx(329580.0)
    # No discrimina por franja horaria (a diferencia de EdeLAP): quedan en None.
    assert factura.energia_activa_punta_kwh is None
    assert factura.potencia_contratada_punta_kw is None
    assert factura.importe_energia_ars == pytest.approx(1356376.0)
    assert factura.importe_total_ars == pytest.approx(22217698.45)
    assert factura.fuente_archivo == "cammesa_202401.pdf"


def test_cammesa_factura_202408_confirma_layout_estable_entre_clientes(tmp_path):
    """Cliente distinto (GAMMA, no BETA) y período distinto: confirma que el parser generaliza
    y no quedó pegado a un solo ejemplar — bug real encontrado y corregido en esta sesión: la
    versión anterior (regex sobre `extract_text()` lineal) fallaba directo contra esta factura."""
    ruta_pdf = str(tmp_path / "cammesa_202408.pdf")
    _generar_pdf_por_palabras(ruta_pdf, PALABRAS_CAMMESA_GAMMA_202408)

    factura = ParserFacturaEnergiaCammesa().parsear(ruta_pdf, PLANTA_ID)

    assert factura.periodo == "2024-08"
    assert factura.numero_factura == "0057-00012408"
    assert factura.energia_activa_total_kwh == pytest.approx(38520.0)
    assert factura.importe_energia_ars == pytest.approx(563764.0)
    assert factura.importe_total_ars == pytest.approx(5531415.15)


def test_cammesa_factura_sin_campos_obligatorios_lanza_ilegible(tmp_path):
    ruta_pdf = str(tmp_path / "cammesa_incompleta.pdf")
    _generar_pdf(ruta_pdf, ["CAMMESA", "FACTURA"])

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        ParserFacturaEnergiaCammesa().parsear(ruta_pdf, PLANTA_ID)


def test_cammesa_pdf_inexistente_lanza_ilegible(tmp_path):
    with pytest.raises(FacturaDistribuidoraIlegibleError):
        ParserFacturaEnergiaCammesa().parsear(str(tmp_path / "no_existe.pdf"), PLANTA_ID)


PALABRAS_CAMMESA_BETA_202410_INTEGRAL = [
    ("0057-00012410", 430, 67),
    ("Periodo", 100, 197),
    ("01/10/2024", 250, 197),
    ("31/10/2024", 400, 197),
    ("289,980", 50, 285),
    ("MWh", 120, 285),
    ("Energía", 180, 285),
    ("Demandada", 250, 285),
    ("SUBTOTAL", 50, 296),
    ("ENERGÍA", 150, 296),
    ("DEMANDADA", 250, 296),
    ("2.562.189", 480, 296),
    ("1,073", 50, 307),
    ("MW", 100, 307),
    ("Cargos", 150, 307),
    ("de", 200, 307),
    ("Potencia", 230, 307),
    ("SUBTOTAL", 50, 318),
    ("CARGOS", 130, 318),
    ("DE", 190, 318),
    ("POTENCIA", 230, 318),
    ("3.462.858", 480, 318),
    ("CARGOS", 50, 328),
    ("ADICIONALES", 120, 328),
    ("DEL", 210, 328),
    ("MEM", 250, 328),
    ("15.602.298", 480, 328),
    ("CARGOS", 50, 361),
    ("RES.MEyM", 130, 361),
    ("281", 200, 361),
    ("125.953", 480, 361),
    ("ACTIVIDAD", 50, 372),
    ("MERCADO", 130, 372),
    ("33.444", 480, 372),
    ("SUBTOTAL", 50, 383),
    ("CARGOS", 130, 383),
    ("TRANSPORTE", 200, 383),
    ("1.517.830", 480, 383),
    ("SUBTOTAL", 250, 475),
    ("23.304.572,00", 480, 475),
    ("I.V.A.", 200, 487),
    ("RESP.", 250, 487),
    ("6.292.234,44", 480, 487),
    ("I.V.A.", 200, 499),
    ("PERCEPCION", 250, 499),
    ("699.137,16", 480, 499),
    ("LEY", 200, 510),
    ("24065", 250, 510),
    ("236.907,60", 480, 510),
    ("TOTAL", 200, 550),
    ("30.532.851,20", 480, 550),
]


def test_cammesa_factura_202410_extrae_desglose_completo_con_palabras(tmp_path):
    ruta_pdf = str(tmp_path / "cammesa_202410.pdf")
    _generar_pdf_por_palabras(ruta_pdf, PALABRAS_CAMMESA_BETA_202410_INTEGRAL)

    factura = ParserFacturaEnergiaCammesa().parsear(ruta_pdf, PLANTA_ID)

    assert factura.periodo == "2024-10"
    assert factura.numero_factura == "0057-00012410"
    assert factura.energia_activa_total_kwh == pytest.approx(289980.0)
    assert factura.importe_energia_ars == pytest.approx(2562189.0)
    assert factura.potencia_adquirida_mem_kw == pytest.approx(1073.0)
    assert factura.importe_potencia_mem_ars == pytest.approx(3462858.0)
    assert factura.importe_adicionales_mem_ars == pytest.approx(15602298.0)
    assert factura.importe_transporte_mem_ars == pytest.approx(1517830.0)
    assert factura.importe_otros_cargos_mem_ars == pytest.approx(159397.0)
    assert factura.importe_neto_ars == pytest.approx(23304572.0)
    assert factura.importe_impuestos_ars == pytest.approx(7228279.2)
    assert factura.importe_total_ars == pytest.approx(30532851.2)
    assert factura.valor_energia_integral_ars_kwh == pytest.approx(23304572.0 / 289980.0)


@pytest.mark.slow
@pytest.mark.timeout(240)
def test_cammesa_12_facturas_reales_extraen_desglose_y_balancean():
    import glob

    rutas = sorted(glob.glob("data/Cliente Beta - CAMMESA/*.pdf"))
    if not rutas:
        pytest.skip("#390: Los PDFs reales no se encuentran presentes en el entorno")
    assert len(rutas) == 12, "Deben existir exactamente 12 facturas reales de CAMMESA"

    parser = ParserFacturaEnergiaCammesa()
    for ruta in rutas:
        factura = parser.parsear(ruta, PLANTA_ID)
        assert factura.proveedor == "CAMMESA"
        assert factura.tipo_dato == "energia"
        assert factura.energia_activa_total_kwh is not None and factura.energia_activa_total_kwh > 0
        assert factura.importe_energia_ars is not None and factura.importe_energia_ars > 0
        assert factura.potencia_adquirida_mem_kw is not None and factura.potencia_adquirida_mem_kw > 0
        assert factura.importe_potencia_mem_ars is not None and factura.importe_potencia_mem_ars > 0
        assert factura.importe_adicionales_mem_ars is not None and factura.importe_adicionales_mem_ars > 0
        assert factura.importe_transporte_mem_ars is not None and factura.importe_transporte_mem_ars > 0
        assert factura.importe_neto_ars is not None and factura.importe_neto_ars > 0
        assert factura.importe_impuestos_ars is not None and factura.importe_impuestos_ars > 0
        assert factura.importe_total_ars > 0

        # Balanceo exacto: partidas netas suman el subtotal neto
        suma_partidas = (
            factura.importe_energia_ars
            + factura.importe_potencia_mem_ars
            + factura.importe_adicionales_mem_ars
            + factura.importe_transporte_mem_ars
            + (factura.importe_otros_cargos_mem_ars or 0.0)
        )
        assert factura.importe_neto_ars == pytest.approx(suma_partidas, abs=1.0)

        # Balanceo exacto: neto + impuestos suman el total
        assert factura.importe_total_ars == pytest.approx(
            factura.importe_neto_ars + factura.importe_impuestos_ars, abs=1.0
        )

        # Tarifa integral mayorista calculada
        assert factura.valor_energia_integral_ars_kwh is not None
        assert factura.valor_energia_integral_ars_kwh == pytest.approx(
            factura.importe_neto_ars / factura.energia_activa_total_kwh
        )


def test_edelap_12_facturas_reales_extraen_desglose_y_balancean():
    import glob

    rutas = sorted(glob.glob("data/Cliente Beta - EDELAP/*.pdf"))
    if not rutas:
        pytest.skip("#390: Los PDFs reales no se encuentran presentes en el entorno")
    assert len(rutas) == 12, "Deben existir exactamente 12 facturas reales de EDELAP"

    parser = ParserFacturaPotenciaEdelap()
    for ruta in rutas:
        factura = parser.parsear(ruta, PLANTA_ID)
        assert factura.proveedor == "EDELAP"
        assert factura.tipo_dato == "potencia"
        assert factura.importe_potencia_ars is not None and factura.importe_potencia_ars > 0
        assert factura.importe_neto_ars is not None and factura.importe_neto_ars > 0
        assert factura.importe_impuestos_ars is not None and factura.importe_impuestos_ars > 0
        assert factura.importe_total_ars > 0

        # Balanceo exacto: neto + impuestos suman el total
        assert factura.importe_total_ars == pytest.approx(
            factura.importe_neto_ars + factura.importe_impuestos_ars, abs=1.0
        )


def test_edelap_sin_total_a_pagar_lanza_ilegible_en_lugar_de_total_cero(tmp_path):
    """#180: un total no encontrado no puede quedar como importe_total_ars=0.0 en silencio."""
    lineas = [linea for linea in LINEAS_EDELAP_202411 if not re.match(r"^1º \d{2}/\d{2}/\d{4} [\d.]+,\d{2}$", linea)]

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="total"):
        _parsear(tmp_path, lineas)


def test_cammesa_sin_total_de_liquidacion_lanza_ilegible_en_lugar_de_total_cero(tmp_path):
    palabras = [p for p in PALABRAS_CAMMESA_BETA_202401 if p[0] not in ("TOTAL", "22.217.698,45")]
    ruta_pdf = str(tmp_path / "cammesa_sin_total.pdf")
    _generar_pdf_por_palabras(ruta_pdf, palabras)

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="total"):
        ParserFacturaEnergiaCammesa().parsear(ruta_pdf, PLANTA_ID)


# --- Validación de formatos y conversión segura (Step 6.1) -----------------------------------------------------------
# Los mismos formatos estrictos rigen en el parser de archivos: un valor mal formado lanza el error de dominio y
# nunca un `ValueError` sin traducir. Cada caso cambia UN token del fixture literal.


def test_edelap_periodo_con_el_mes_fuera_de_01_a_12_lanza_ilegible(tmp_path):
    lineas = _variante(LINEAS_EDELAP_202411, "Período: 202411 Nº", "Período: 202413 Nº")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="mes inválido"):
        _parsear(tmp_path, lineas)


def test_edelap_potencia_contratada_malformada_lanza_ilegible_y_no_value_error(tmp_path):
    lineas = _variante(LINEAS_EDELAP_202411, "Transporte Punta: 740.000", "Transporte Punta: 8.0.0")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Potencia contratada punta"):
        _parsear(tmp_path, lineas)


def test_edelap_total_con_miles_mal_agrupados_lanza_ilegible_y_no_value_error(tmp_path):
    lineas = [linea.replace("20.877.663,46", "20.877.6.63,46") for linea in LINEAS_EDELAP_202411]

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Total a pagar"):
        _parsear(tmp_path, lineas)


def test_edelap_cero_dias_facturados_lanza_ilegible(tmp_path):
    lineas = _variante(LINEAS_EDELAP_202411, "Días: 30", "Días: 0")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="al menos 1"):
        _parsear(tmp_path, lineas)


def test_edelap_numero_de_factura_sin_digitos_lanza_ilegible(tmp_path):
    lineas = _variante(LINEAS_EDELAP_202411, "Nº de factura:0020-00012411", "Nº de factura:-")

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="Número de factura"):
        _parsear(tmp_path, lineas)


def test_edelap_con_los_formatos_validos_conserva_el_numero_de_factura_y_los_dias(tmp_path):
    """Regresión: los formatos de los fixtures siguen aceptándose tal cual."""
    factura = _parsear(tmp_path, LINEAS_EDELAP_202411)

    assert factura.periodo == "2024-11"
    assert factura.numero_factura == "0020-00012411"
    assert factura.dias_facturados == 30
    assert factura.importe_total_ars == pytest.approx(20877663.46)


def test_cammesa_total_con_miles_mal_agrupados_lanza_ilegible_y_no_value_error(tmp_path):
    palabras = [
        ("30.53.851,20" if texto == "30.532.851,20" else texto, x, top)
        for texto, x, top in (PALABRAS_CAMMESA_BETA_202410_INTEGRAL)
    ]
    ruta_pdf = str(tmp_path / "cammesa_total_mal_agrupado.pdf")
    _generar_pdf_por_palabras(ruta_pdf, palabras)

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        ParserFacturaEnergiaCammesa().parsear(ruta_pdf, PLANTA_ID)
