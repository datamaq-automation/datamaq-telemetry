"""tests/unit/test_dispositivos_area_mapping.py — Test de verificación para area_id y nodo_unifilar_id en DTO Dispositivo."""

from unittest.mock import MagicMock

from src.application.use_cases.gestionar_dispositivos import GestionarDispositivosUseCase
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository


def test_dispositivo_area_id_and_nodo_unifilar_id_mapping():
    yaml_repo = YamlOrganizacionesRepository(data_dir="tests/fixtures/data_sintetica")
    mock_dev_repo = MagicMock()

    alfa_dev1 = Dispositivo(
        id="aaaaaaaa-0000-4000-8000-000000000001",
        device_uid=MacAddress("AA:00:00:00:00:01"),
        nombre="SmartPlus Trifásico #1",
        planta_id="22222222-2222-4222-8222-222222222221",
    )
    alfa_dev2 = Dispositivo(
        id="aaaaaaaa-0000-4000-8000-000000000002",
        device_uid=MacAddress("AA:00:00:00:00:02"),
        nombre="Powermeter-BF2C",
        planta_id="22222222-2222-4222-8222-222222222221",
    )
    mock_dev_repo.listar.return_value = [alfa_dev1, alfa_dev2]

    use_case = GestionarDispositivosUseCase(
        repo_dispositivos=mock_dev_repo,
        repo_organizaciones=yaml_repo,
    )

    dtos = use_case.listar_dispositivos(planta_id="22222222-2222-4222-8222-222222222221")

    assert len(dtos) == 2
    assert dtos[0].area_id == "zone-alfa-principal-sala-trafo-1"
    assert dtos[0].nodo_unifilar_id == "node-alfa-principal-tgbt-4"

    assert dtos[1].area_id == "zone-alfa-principal-sala-trafo-2"
    assert dtos[1].nodo_unifilar_id == "node-alfa-principal-tgbt-5"
