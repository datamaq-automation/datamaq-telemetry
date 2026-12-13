"""tests/unit/test_factura_distribuidora.py — Entidad FacturaDistribuidora y su repositorio YAML."""

import dataclasses

import pytest
import yaml

from src.application.mappers.sge_mapper import factura_to_dto
from src.domain.sge.entities import FacturaDistribuidora
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

PLANTA_A = "planta-a"
PLANTA_B = "planta-b"


def _factura(**overrides) -> FacturaDistribuidora:
    """Factura con ambos tipos de campo poblados, solo para probar cómodamente las properties
    calculadas — un documento real trae uno u otro, nunca los dos (ver `tipo_dato`)."""
    base = dict(
        id="planta-a-2026-08-potencia",
        planta_id=PLANTA_A,
        periodo="2026-08",
        proveedor="EDELAP",
        tipo_dato="potencia",
        numero_factura="0020-01988580",
        importe_total_ars=21031736.78,
        tarifa="T5M12",
        dias_facturados=30,
        energia_activa_punta_kwh=68310.0,
        energia_activa_resto_kwh=187506.0,
        energia_activa_valle_kwh=59994.0,
        potencia_contratada_punta_kw=800.0,
        potencia_contratada_fuera_punta_kw=850.0,
        potencia_adquirida_punta_kw=1049.0,
        potencia_adquirida_fuera_punta_kw=1082.0,
        importe_potencia_ars=7664856.62,
        importe_energia_ars=638572.35,
    )
    base.update(overrides)
    return FacturaDistribuidora(**base)


def test_es_frozen():
    factura = _factura()
    with pytest.raises(dataclasses.FrozenInstanceError):
        factura.periodo = "2026-09"  # type: ignore[misc]


def test_energia_facturada_kwh_suma_las_tres_franjas():
    factura = _factura()
    assert factura.energia_facturada_kwh == pytest.approx(68310.0 + 187506.0 + 59994.0)
    assert factura.energia_facturada_kwh == pytest.approx(315810.0)


def test_energia_facturada_kwh_none_si_falta_alguna_franja():
    factura = _factura(energia_activa_valle_kwh=None)
    assert factura.energia_facturada_kwh is None


def test_potencia_excedida_punta_y_fuera_punta():
    factura = _factura()
    assert factura.potencia_excedida_punta_kw == pytest.approx(249.0)
    assert factura.potencia_excedida_fuera_punta_kw == pytest.approx(232.0)


def test_potencia_excedida_none_si_falta_dato_de_potencia():
    factura = _factura(potencia_adquirida_punta_kw=None)
    assert factura.potencia_excedida_punta_kw is None


def test_potencia_excedida_no_negativa_cuando_adquirida_menor_a_contratada():
    factura = _factura(potencia_adquirida_punta_kw=500.0, potencia_contratada_punta_kw=800.0)
    assert factura.potencia_excedida_punta_kw == 0.0


def test_valor_energia_ars_kwh_promedio():
    factura = _factura()
    esperado = 638572.35 / 315810.0
    assert factura.valor_energia_ars_kwh_promedio == pytest.approx(esperado)


def test_valor_energia_ars_kwh_promedio_sin_energia_no_divide_por_cero():
    factura = _factura(
        energia_activa_punta_kwh=0.0,
        energia_activa_resto_kwh=0.0,
        energia_activa_valle_kwh=0.0,
    )
    assert factura.valor_energia_ars_kwh_promedio is None


def test_valor_energia_ars_kwh_promedio_none_si_falta_importe():
    factura = _factura(importe_energia_ars=None)
    assert factura.valor_energia_ars_kwh_promedio is None


def test_factura_solo_potencia_deja_campos_de_energia_en_none():
    """Un documento real de un solo tipo (ej. potencia de EdeLAP) no trae energía."""
    factura = FacturaDistribuidora(
        id="planta-a-2026-08-potencia",
        planta_id=PLANTA_A,
        periodo="2026-08",
        proveedor="EDELAP",
        tipo_dato="potencia",
        numero_factura="0020-01988580",
        importe_total_ars=7664856.62,
        potencia_contratada_punta_kw=800.0,
        potencia_adquirida_punta_kw=1049.0,
    )
    assert factura.energia_facturada_kwh is None
    assert factura.valor_energia_ars_kwh_promedio is None
    assert factura.potencia_excedida_punta_kw == pytest.approx(249.0)


@pytest.fixture
def data_dir(tmp_path):
    contenido = {
        "facturas": [
            {
                "planta_id": PLANTA_A,
                "periodo": "2026-07",
                "proveedor": "EDELAP",
                "tipo_dato": "potencia",
                "numero_factura": "f-a-07",
                "importe_total_ars": 100.0,
            },
            {
                "planta_id": PLANTA_A,
                "periodo": "2026-08",
                "proveedor": "EDELAP",
                "tipo_dato": "potencia",
                "numero_factura": "f-a-08-p",
                "importe_total_ars": 200.0,
            },
            {
                "planta_id": PLANTA_A,
                "periodo": "2026-08",
                "proveedor": "CAMMESA",
                "tipo_dato": "energia",
                "numero_factura": "f-a-08-e",
                "importe_total_ars": 50.0,
                "energia_activa_punta_kwh": 999.0,
            },
            {
                "planta_id": PLANTA_B,
                "periodo": "2026-08",
                "proveedor": "EDELAP",
                "tipo_dato": "potencia",
                "numero_factura": "f-b-08",
                "importe_total_ars": 999.0,
            },
        ]
    }
    (tmp_path / "facturas_distribuidora.yml").write_text(yaml.safe_dump(contenido), encoding="utf-8")
    return str(tmp_path)


def test_obtener_facturas_planta_orden_descendente_por_periodo(data_dir):
    repo = YamlOrganizacionesRepository(data_dir=data_dir)
    facturas = repo.obtener_facturas_planta(PLANTA_A)
    assert [f.periodo for f in facturas] == ["2026-08", "2026-08", "2026-07"]


def test_obtener_facturas_planta_dos_documentos_mismo_periodo(data_dir):
    repo = YamlOrganizacionesRepository(data_dir=data_dir)
    facturas = repo.obtener_facturas_planta(PLANTA_A)
    del_periodo = [f for f in facturas if f.periodo == "2026-08"]
    assert {f.tipo_dato for f in del_periodo} == {"potencia", "energia"}


def test_obtener_facturas_planta_filtra_por_planta(data_dir):
    repo = YamlOrganizacionesRepository(data_dir=data_dir)
    facturas = repo.obtener_facturas_planta(PLANTA_B)
    assert len(facturas) == 1
    assert facturas[0].importe_total_ars == 999.0


def test_obtener_facturas_planta_sin_facturas_devuelve_lista_vacia(data_dir):
    repo = YamlOrganizacionesRepository(data_dir=data_dir)
    assert repo.obtener_facturas_planta("planta-inexistente") == []


def test_obtener_facturas_planta_sin_archivo_devuelve_lista_vacia(tmp_path):
    repo = YamlOrganizacionesRepository(data_dir=str(tmp_path))
    assert repo.obtener_facturas_planta(PLANTA_A) == []


_REGISTRADA_202411 = dict(
    energia_registrada_punta_kwh=68310.0,
    energia_registrada_resto_kwh=187506.0,
    energia_registrada_valle_kwh=59994.0,
    energia_registrada_total_kwh=315810.0,
    energia_reactiva_punta_kvarh=29538.0,
    energia_reactiva_resto_kvarh=83304.0,
    energia_reactiva_valle_kvarh=23202.0,
)


def _documento_potencia_con_registrada() -> FacturaDistribuidora:
    """Documento EDELAP 2024-11 real: potencia + energía registrada por el medidor, sin energía
    facturada (esa la emite CAMMESA, decisión 2026-09-28 D1)."""
    return FacturaDistribuidora(
        id="planta-a-2024-11-potencia",
        planta_id=PLANTA_A,
        periodo="2024-11",
        proveedor="EDELAP",
        tipo_dato="potencia",
        numero_factura="0020-01988580",
        importe_total_ars=21031736.78,
        potencia_contratada_punta_kw=800.0,
        potencia_adquirida_punta_kw=1049.0,
        **_REGISTRADA_202411,
    )


def test_energia_registrada_no_alimenta_la_energia_facturada():
    """D2: la registrada es la lectura del medidor de la distribuidora, no energía facturada."""
    factura = _documento_potencia_con_registrada()
    assert factura.energia_registrada_total_kwh == pytest.approx(315810.0)
    assert factura.energia_facturada_kwh is None
    assert factura.valor_energia_ars_kwh_promedio is None


def test_repositorio_lee_la_energia_registrada_del_yaml(tmp_path):
    fila = {
        "planta_id": PLANTA_A,
        "periodo": "2024-11",
        "proveedor": "EDELAP",
        "tipo_dato": "potencia",
        "numero_factura": "0020-01988580",
        "importe_total_ars": 21031736.78,
        # enteros en el YAML, como los emite el importador
        **{k: int(v) for k, v in _REGISTRADA_202411.items()},
    }
    (tmp_path / "facturas_distribuidora.yml").write_text(yaml.safe_dump({"facturas": [fila]}), encoding="utf-8")
    [factura] = YamlOrganizacionesRepository(data_dir=str(tmp_path)).obtener_facturas_planta(PLANTA_A)
    for campo, valor in _REGISTRADA_202411.items():
        assert getattr(factura, campo) == valor
        assert isinstance(getattr(factura, campo), float)
    assert factura.energia_facturada_kwh is None


def test_dto_expone_la_energia_registrada_en_camel_case_sin_energia_facturada():
    datos = factura_to_dto(_documento_potencia_con_registrada()).model_dump()
    assert datos["energiaRegistradaPuntaKwh"] == 68310.0
    assert datos["energiaRegistradaRestoKwh"] == 187506.0
    assert datos["energiaRegistradaValleKwh"] == 59994.0
    assert datos["energiaRegistradaTotalKwh"] == 315810.0
    assert datos["energiaReactivaPuntaKvarh"] == 29538.0
    assert datos["energiaReactivaRestoKvarh"] == 83304.0
    assert datos["energiaReactivaValleKvarh"] == 23202.0
    assert datos["energiaFacturadaKwh"] is None
    assert datos["energiaActivaPuntaKwh"] is None


def test_valor_potencia_ars_kw_promedio_con_y_sin_exceso():
    # Factura con exceso: contratada 800+850=1650, adquirida 1049 (exc 249) y 1082 (exc 232) -> total 2131 kW
    factura = _factura()
    esperado = 7664856.62 / 2131.0
    assert factura.valor_potencia_ars_kw_promedio == pytest.approx(esperado)

    # Factura sin exceso: contratada 800+850=1650, adquirida 500 y 600 -> total 1650 kW
    factura_sin_exceso = _factura(
        potencia_adquirida_punta_kw=500.0,
        potencia_adquirida_fuera_punta_kw=600.0,
        importe_potencia_ars=3300000.0,
    )
    assert factura_sin_exceso.valor_potencia_ars_kw_promedio == pytest.approx(3300000.0 / 1650.0)

    # Factura sin importe de potencia
    factura_sin_importe = _factura(importe_potencia_ars=None)
    assert factura_sin_importe.valor_potencia_ars_kw_promedio is None


def test_campos_desglose_cammesa_opcionales_por_defecto():
    factura = _factura()
    assert factura.potencia_adquirida_mem_kw is None
    assert factura.importe_potencia_mem_ars is None
    assert factura.importe_adicionales_mem_ars is None
    assert factura.importe_transporte_mem_ars is None
    assert factura.importe_otros_cargos_mem_ars is None
    assert factura.importe_neto_ars is None
    assert factura.importe_impuestos_ars is None
    assert factura.valor_energia_integral_ars_kwh is None


def test_valor_energia_integral_ars_kwh_calculo_correcto():
    # Caso real BETA 2024-10:
    # 300.960 kWh demandados, neto $ 22.551.140,00 -> $ 74.93068846... / kWh
    factura = _factura(
        energia_activa_total_kwh=300960.0,
        importe_neto_ars=22551140.00,
        potencia_adquirida_mem_kw=1089.0,
        importe_potencia_mem_ars=3079473.0,
        importe_adicionales_mem_ars=14419642.0,
        importe_transporte_mem_ars=1785216.0,
        importe_otros_cargos_mem_ars=149465.0,
        importe_impuestos_ars=6981130.32,
        importe_total_ars=29532270.32,
    )
    esperado = 22551140.0 / 300960.0
    assert factura.valor_energia_integral_ars_kwh == pytest.approx(esperado)
    assert factura.potencia_adquirida_mem_kw == 1089.0
    assert factura.importe_potencia_mem_ars == 3079473.0
    assert factura.importe_adicionales_mem_ars == 14419642.0
    assert factura.importe_transporte_mem_ars == 1785216.0
    assert factura.importe_otros_cargos_mem_ars == 149465.0
    assert factura.importe_neto_ars == 22551140.00
    assert factura.importe_impuestos_ars == 6981130.32


def test_valor_energia_integral_ars_kwh_none_si_falta_energia_o_neto():
    factura_sin_neto = _factura(energia_activa_total_kwh=300960.0, importe_neto_ars=None)
    assert factura_sin_neto.valor_energia_integral_ars_kwh is None

    factura_sin_energia = _factura(
        energia_activa_punta_kwh=None,
        energia_activa_resto_kwh=None,
        energia_activa_valle_kwh=None,
        energia_activa_total_kwh=None,
        importe_neto_ars=22551140.0,
    )
    assert factura_sin_energia.valor_energia_integral_ars_kwh is None

    factura_energia_cero = _factura(energia_activa_total_kwh=0.0, importe_neto_ars=22551140.0)
    assert factura_energia_cero.valor_energia_integral_ars_kwh is None


def test_coexistencia_valor_monomico_e_integral():
    # Coexistencia de precio spot monómico ($ 10,358/kWh) y precio integral ($ 74,93/kWh)
    factura = _factura(
        energia_activa_total_kwh=300960.0,
        importe_energia_ars=3117344.0,
        importe_neto_ars=22551140.0,
    )
    assert factura.valor_energia_ars_kwh_promedio == pytest.approx(3117344.0 / 300960.0)
    assert factura.valor_energia_integral_ars_kwh == pytest.approx(22551140.0 / 300960.0)


def test_dto_expone_desglose_cammesa_en_camel_case():
    factura = _factura(
        energia_activa_total_kwh=300960.0,
        importe_neto_ars=22551140.0,
        potencia_adquirida_mem_kw=1089.0,
        importe_potencia_mem_ars=3079473.0,
        importe_adicionales_mem_ars=14419642.0,
        importe_transporte_mem_ars=1785216.0,
        importe_otros_cargos_mem_ars=149465.0,
        importe_impuestos_ars=6981130.32,
        importe_total_ars=29532270.32,
    )
    dto = factura_to_dto(factura)
    datos = dto.model_dump(by_alias=True)

    assert datos["potenciaAdquiridaMemKw"] == 1089.0
    assert datos["importePotenciaMemArs"] == 3079473.0
    assert datos["importeAdicionalesMemArs"] == 14419642.0
    assert datos["importeTransporteMemArs"] == 1785216.0
    assert datos["importeOtrosCargosMemArs"] == 149465.0
    assert datos["importeNetoArs"] == 22551140.0
    assert datos["importeImpuestosArs"] == 6981130.32
    assert datos["valorEnergiaIntegralArsKwh"] == pytest.approx(22551140.0 / 300960.0)
