# tests/unit/test_extractor_factura_en_memoria.py
from types import SimpleNamespace

import pytest

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.pdfplumber import extractor_factura_en_memoria as modulo


def test_rechaza_pdf_vacio():
    extractor = modulo.ExtractorFacturaEnMemoria()

    with pytest.raises(FacturaDistribuidoraIlegibleError):
        extractor.extraer(b"")


def test_rechaza_distribuidora_no_soportada(monkeypatch):
    monkeypatch.setattr(
        modulo,
        "_extraer_texto_desde_bytes",
        lambda contenido: "FACTURA EDENOR",
    )
    monkeypatch.setattr(
        modulo,
        "_normalizar_distribuidora",
        lambda texto: "EDENOR",
    )

    extractor = modulo.ExtractorFacturaEnMemoria()

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="no soportada"):
        extractor.extraer(b"PDF simulado")


def test_rechaza_factura_edelap_sin_campos_obligatorios(monkeypatch):
    monkeypatch.setattr(
        modulo,
        "_extraer_texto_desde_bytes",
        lambda contenido: "FACTURA EDELAP",
    )
    monkeypatch.setattr(
        modulo,
        "_normalizar_distribuidora",
        lambda texto: "EDELAP",
    )

    extractor = modulo.ExtractorFacturaEnMemoria()

    with pytest.raises(FacturaDistribuidoraIlegibleError, match="período"):
        extractor.extraer(b"PDF simulado")


def test_extrae_factura_edelap_y_separa_energia_registrada(monkeypatch):
    texto = """
    Período:
    202411 Nº de factura
    Transporte Punta: 500.000 Transporte Fuera Punta: 450.000
    Potencia punta 605 583 1.800 1049 R
    Potencia resto 605 583 1.800 800 R
    Potencia valle 605 583 1.800 750 R
    Nº de factura: 123456-1
    Tipo de tarifa: T3
    Días: 30
    Vencimientos Recargo
    1º 10/12/2024 21.031.736,78
    """

    energia_simulada = SimpleNamespace(
        total_kwh=150000.0,
        reactiva_punta_kvarh=12000.0,
        reactiva_resto_kvarh=8000.0,
        reactiva_valle_kvarh=5000.0,
    )

    monkeypatch.setattr(
        modulo,
        "_extraer_texto_desde_bytes",
        lambda contenido: texto,
    )
    monkeypatch.setattr(
        modulo,
        "_normalizar_distribuidora",
        lambda contenido: "EDELAP",
    )
    monkeypatch.setattr(
        modulo,
        "_energia_registrada",
        lambda texto, referencia: energia_simulada,
    )

    extractor = modulo.ExtractorFacturaEnMemoria()
    resultado = extractor.extraer(b"PDF simulado")

    assert resultado.distribuidora == "EDELAP"
    assert resultado.periodo == "2024-11"
    assert resultado.numero_factura == "123456-1"
    assert resultado.dias_facturados == 30

    assert resultado.potencia_contratada_punta_kw == 500.0
    assert resultado.potencia_contratada_fuera_punta_kw == 450.0
    assert resultado.potencia_registrada_punta_kw == 1049.0
    assert resultado.potencia_registrada_fuera_punta_kw == 800.0

    assert resultado.energia_registrada_activa_kwh == 150000.0
    assert resultado.energia_registrada_reactiva_punta_kvarh == 12000.0
    assert resultado.energia_registrada_reactiva_resto_kvarh == 8000.0
    assert resultado.energia_registrada_reactiva_valle_kvarh == 5000.0

    # La energía registrada no debe confundirse con la facturada.
    assert resultado.energia_activa_kwh is None
    assert resultado.energia_reactiva_inductiva_kvarh is None
    assert resultado.energia_reactiva_capacitiva_kvarh is None

    assert resultado.total_a_pagar_ars == 21031736.78
