# tests/unit/test_verificador_consistencia.py
from unittest.mock import MagicMock

from src.infrastructure.sqlalchemy.verificador_consistencia import verificar_consistencia_organizaciones


def test_verificar_consistencia_organizaciones_sin_huerfanos():
    mock_db = MagicMock()
    mock_yaml_repo = MagicMock()

    org1 = MagicMock()
    org1.id = "org-1"
    org2 = MagicMock()
    org2.id = "org-2"
    mock_yaml_repo.listar_organizaciones.return_value = [org1, org2]

    user1 = MagicMock()
    user1.id = "user-1"
    user1.username = "juan"
    user1.organization_id = "org-1"
    mock_db.query().filter().all.return_value = [user1]

    res = verificar_consistencia_organizaciones(mock_db, mock_yaml_repo)

    assert res["total_usuarios_con_org"] == 1
    assert res["usuarios_huerfanos"] == 0
    assert res["orgs_validas_yaml"] == 2


def test_verificar_consistencia_organizaciones_con_huerfanos():
    mock_db = MagicMock()
    mock_yaml_repo = MagicMock()

    org1 = MagicMock()
    org1.id = "org-1"
    mock_yaml_repo.listar_organizaciones.return_value = [org1]

    user1 = MagicMock()
    user1.id = "user-1"
    user1.username = "juan"
    user1.organization_id = "org-fantasma"
    mock_db.query().filter().all.return_value = [user1]

    res = verificar_consistencia_organizaciones(mock_db, mock_yaml_repo)

    assert res["total_usuarios_con_org"] == 1
    assert res["usuarios_huerfanos"] == 1
    assert res["orgs_validas_yaml"] == 1


def test_verificar_consistencia_crea_organizacion_antes_de_planta_con_fk():
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from src.domain.telemetria.entities import Organizacion, Planta
    from src.infrastructure.sqlalchemy.models import FacilityModel, OrganizationModel
    from tests.helpers.esquema import crear_esquema

    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    crear_esquema(engine)
    session = sessionmaker(bind=engine)()

    mock_yaml_repo = MagicMock()
    mock_yaml_repo.listar_organizaciones.return_value = [
        Organizacion(id="org-nueva", nombre="Org Nueva", cuit="30-77777777-7")
    ]
    mock_yaml_repo.listar_plantas.return_value = [
        Planta(id="planta-nueva", organizacion_id="org-nueva", nombre="Planta Nueva")
    ]
    mock_yaml_repo.obtener_dispositivos_layout.return_value = []

    res = verificar_consistencia_organizaciones(session, mock_yaml_repo)

    assert res["orgs_validas_yaml"] == 1
    assert session.get(OrganizationModel, "org-nueva") is not None
    assert session.get(FacilityModel, "planta-nueva") is not None
    session.close()
    engine.dispose()
