"""tests/unit/test_seed_activos_unifilar.py — Tests para el sembrador de activos unifilares."""

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from scripts.seed_activos_unifilar_desde_yaml import sembrar_activos_unifilar
from src.domain.telemetria.entities import NodoUnifilar, Planta
from src.domain.telemetria.ports import RepositorioOrganizacionesPort
from src.domain.telemetria.value_objects import CoordenadasNodoUnifilar, TipoNodoUnifilar
from src.infrastructure.sqlalchemy.models import Base, FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.repositories.activos_unifilar_repository import (
    MySQLActivosUnifilarRepository,
)
from tests.helpers.esquema import crear_esquema


class FakeYamlOrganizacionesRepo(RepositorioOrganizacionesPort):
    def __init__(self, plantas: list[Planta], nodos: dict[str, list[NodoUnifilar]]) -> None:
        self._plantas = plantas
        self._nodos = nodos

    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        return self._plantas

    def obtener_nodos_unifilar(self, planta_id: str) -> list[NodoUnifilar]:
        return self._nodos.get(planta_id, [])

    # Métodos no usados en el sembrador
    def obtener_por_id(self, organizacion_id: str):
        return None

    def listar_organizaciones(self):
        return []

    def obtener_planta_por_id(self, planta_id: str):
        return None

    def obtener_lineas_base_planta(self, planta_id: str):
        return []

    def obtener_zonas_planta(self, planta_id: str):
        return []

    def obtener_dispositivos_layout(self, planta_id: str):
        return []

    def obtener_instalacion_medidor(self, dispositivo_id: str):
        return None

    def dispositivos_con_energia_desde_potencia_corregida(self):
        return frozenset()

    def obtener_facturas_planta(self, planta_id: str):
        return []


@pytest.fixture()
def db() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    crear_esquema(engine)
    factory = sessionmaker(bind=engine)
    session = factory()

    org = OrganizationModel(id="org-1")
    planta = FacilityModel(id="planta-1", organization_id="org-1", name="Planta Central")
    session.add_all([org, planta])
    session.commit()

    yield session

    session.close()
    Base.metadata.drop_all(engine)


def test_sembrar_activos_unifilar_completo(db: Session) -> None:
    nodo1 = NodoUnifilar(
        id="nodo-acometida",
        planta_id="planta-1",
        nombre="Cabecera MT",
        tipo=TipoNodoUnifilar.ACOMETIDA,
        tension_nominal_v=13200.0,
        capacidad_convenida_kw=500.0,
        coordenadas=CoordenadasNodoUnifilar(x=10.0, y=20.0, ancho=50.0, orientacion="horizontal"),
    )
    nodo2 = NodoUnifilar(
        id="nodo-tgbt",
        planta_id="planta-1",
        nombre="TGBT 1",
        tipo=TipoNodoUnifilar.TGBT,
        tension_nominal_v=380.0,
        parent_id="nodo-acometida",
        device_id=None,
    )

    planta = Planta(id="planta-1", organizacion_id="org-1", nombre="Planta Central")
    yaml_repo = FakeYamlOrganizacionesRepo(
        plantas=[planta],
        nodos={"planta-1": [nodo1, nodo2]},
    )

    # 1. Prueba Dry-Run (no debe persistir nada)
    total_dry = sembrar_activos_unifilar(db, yaml_repo, dry_run=True)  # type: ignore[arg-type]
    assert total_dry == 2

    repo_activos = MySQLActivosUnifilarRepository(db)
    assert len(repo_activos.listar_por_planta("planta-1")) == 0

    # 2. Prueba Ejecución Real
    total_real = sembrar_activos_unifilar(db, yaml_repo, dry_run=False)  # type: ignore[arg-type]
    assert total_real == 2

    activos = repo_activos.listar_por_planta("planta-1")
    assert len(activos) == 2

    acometida = repo_activos.obtener_por_id("nodo-acometida")
    assert acometida is not None
    assert acometida.nombre == "Cabecera MT"
    assert acometida.posicion_x == 10.0
    assert acometida.potencia_nominal_kw == 500.0

    tgbt = repo_activos.obtener_por_id("nodo-tgbt")
    assert tgbt is not None
    assert tgbt.parent_id == "nodo-acometida"
