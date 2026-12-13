"""tests/unit/test_nodo_unifilar_potencia_contratada.py

Pruebas unitarias para el soporte GitOps de potencia contratada en nodos unifilar (acometida).
"""

from src.infrastructure.yaml.repositories.organizaciones_repository import (
    YamlOrganizacionesRepository,
    _parsear_nodo_unifilar,
)


def test_parsear_nodo_unifilar_con_franjas_diferenciadas():
    nodo_dict = {
        "id": "nodo-acometida-1",
        "nombre": "Acometida MT",
        "tipo": "acometida",
        "tension_nominal_v": 13200.0,
        "potencia_contratada_punta_kw": 800.0,
        "potencia_contratada_fuera_punta_kw": 850.0,
    }

    nodo = _parsear_nodo_unifilar(nodo_dict, planta_id="planta-1")
    assert nodo.potencia_contratada_punta_kw == 800.0
    assert nodo.potencia_contratada_fuera_punta_kw == 850.0


def test_parsear_nodo_unifilar_con_potencia_contratada_kw_unica_replica_en_ambas_franjas():
    # Si solo se declara potencia_contratada_kw, se replica en ambas franjas según spec
    nodo_dict = {
        "id": "nodo-acometida-2",
        "nombre": "Acometida BT",
        "tipo": "acometida",
        "tension_nominal_v": 380.0,
        "potencia_contratada_kw": 250.0,
    }

    nodo = _parsear_nodo_unifilar(nodo_dict, planta_id="planta-2")
    assert nodo.potencia_contratada_punta_kw == 250.0
    assert nodo.potencia_contratada_fuera_punta_kw == 250.0


def test_parsear_nodo_unifilar_sin_potencia_contratada():
    nodo_dict = {
        "id": "nodo-carga-1",
        "nombre": "Motor 1",
        "tipo": "carga",
        "tension_nominal_v": 380.0,
    }

    nodo = _parsear_nodo_unifilar(nodo_dict, planta_id="planta-3")
    assert nodo.potencia_contratada_punta_kw is None
    assert nodo.potencia_contratada_fuera_punta_kw is None


def test_carga_desde_organizaciones_yml_real():
    repo = YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica")
    nodos_alfa = repo.obtener_nodos_unifilar("22222222-2222-4222-8222-222222222221")
    acometida_alfa = next((n for n in nodos_alfa if n.id == "node-alfa-principal-acometida-1"), None)
    assert acometida_alfa is not None
    assert acometida_alfa.potencia_contratada_punta_kw == 848.4
    assert acometida_alfa.potencia_contratada_fuera_punta_kw == 848.4
