"""tests/unit/test_migrar_facturas_yaml_a_sql.py — Tests del script de migración de facturas YAML a SQL."""

from decimal import Decimal
from pathlib import Path

import pytest

from scripts.migrar_facturas_yaml_a_sql import (
    _migrar_facturas_edelap_upp,
    _migrar_liquidaciones_edesur_durax,
)


@pytest.fixture
def base_dir():
    return Path(__file__).resolve().parents[2]


def test_migrar_facturas_edelap_formato(base_dir):
    ruta_upp = base_dir / "data" / "facturas_distribuidora.yml"
    if not ruta_upp.exists():
        pytest.skip("#390: data/facturas_distribuidora.yml no disponible en este entorno (transicion GitOps)")

    facturas = _migrar_facturas_edelap_upp(ruta_upp)
    assert len(facturas) == 12
    for f in facturas:
        assert f.distribuidora == "edelap"
        assert f.organizacion_id == "upp"
        assert f.planta_id == "upp_la_plata"
        assert f.acometida_id == "acometida_principal"
        assert f.metodo_ingesta == "pdf_nativo"
        assert f.total_facturado_ars > Decimal("0")
        assert f.cargos_potencia_ars > Decimal("0")
        assert f.csc_kw > Decimal("0")


def test_migrar_liquidaciones_edesur_formato(base_dir):
    ruta_durax = base_dir / "data" / "Cristal Avellaneda - EDESUR" / "transcripcion.yml"
    if not ruta_durax.exists():
        pytest.skip("#390: data/Cristal Avellaneda - EDESUR/transcripcion.yml no disponible (transicion GitOps)")

    facturas = _migrar_liquidaciones_edesur_durax(ruta_durax)
    assert len(facturas) == 12
    for f in facturas:
        assert f.distribuidora == "edesur"
        assert f.organizacion_id == "durax"
        assert f.planta_id == "durax_avellaneda"
        assert f.acometida_id == "acometida_principal"
        assert f.metodo_ingesta == "ocr_asistido"
        assert f.csc_kw == Decimal("848.40")
        assert f.total_facturado_ars > Decimal("0")
        assert f.cargos_potencia_ars > Decimal("0")


def test_rutas_inexistentes_retornan_lista_vacia(tmp_path):
    ruta_inexistente = tmp_path / "inexistente.yml"
    assert _migrar_facturas_edelap_upp(ruta_inexistente) == []
    assert _migrar_liquidaciones_edesur_durax(ruta_inexistente) == []
