"""tests/unit/infrastructure/test_topologia_repositories.py — Pruebas de integración de Repositorios SQLAlchemy y Data Mappers de topología."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.domain.topologia.entities import (
    ActivoUnifilar,
    Organizacion,
    Planta,
    ZonaPlanta,
)
from src.domain.topologia.value_objects import (
    CUIT,
    CoordenadasPlano2D,
    DimensionPlano2D,
    EmailContacto,
    TensionNominal,
    TipoActivoElectrico,
)
from src.infrastructure.sqlalchemy.models import Base, DeviceModel
from src.infrastructure.sqlalchemy.repositories.topologia_repositories import (
    MySQLActivoUnifilarRepository,
    MySQLOrganizacionesRepository,
    MySQLPlantasRepository,
)
from src.infrastructure.sqlalchemy.topologia_uow import MySQLUnitOfWork


@pytest.fixture
def db_session():
    """Sesión SQLite en memoria con el esquema Base completo y soporte de FKs activado."""
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        from src.infrastructure.sqlalchemy.models import DeviceModel

        for dev_id in ["PM_HORNOS_1", "PM_CORTE_1", "DEV_MAQ_1", "DEV_TGBT_1"]:
            session.add(
                DeviceModel(
                    id=dev_id,
                    facility_id=None,
                    device_uid=dev_id,
                    name=f"Device {dev_id}",
                )
            )
        session.commit()
        yield session


class TestOrganizacionRepository:
    """Pruebas del repositorio MySQLOrganizacionesRepository."""

    def test_guardar_y_obtener_por_id(self, db_session: Session):
        repo = MySQLOrganizacionesRepository(db_session)
        org = Organizacion(
            id="org_durax",
            nombre="Cristal Avellaneda",
            cuit=CUIT("30-70857948-9"),
            email_contacto=EmailContacto("energia@durax.com.ar"),
            telefono_contacto="+54 11 4200-0000",
            es_cooperativa=True,
        )

        repo.guardar(org)
        db_session.commit()

        recuperada = repo.obtener_por_id("org_durax")
        assert recuperada is not None
        assert recuperada.id == "org_durax"
        assert recuperada.nombre == "Cristal Avellaneda"
        assert recuperada.cuit == CUIT("30-70857948-9")
        assert recuperada.email_contacto == EmailContacto("energia@durax.com.ar")
        assert recuperada.es_cooperativa is True

    def test_obtener_por_cuit(self, db_session: Session):
        repo = MySQLOrganizacionesRepository(db_session)
        cuit = CUIT("30-70857948-9")
        org = Organizacion(id="org_1", nombre="Empresa Test", cuit=cuit)
        repo.guardar(org)
        db_session.commit()

        recuperada = repo.obtener_por_cuit(cuit)
        assert recuperada is not None
        assert recuperada.id == "org_1"

        cuit_inexistente = CUIT("20-12345678-6")
        assert repo.obtener_por_cuit(cuit_inexistente) is None

    def test_listar_todas(self, db_session: Session):
        repo = MySQLOrganizacionesRepository(db_session)
        org1 = Organizacion(id="org_b", nombre="Beta S.A.")
        org2 = Organizacion(id="org_a", nombre="Alfa S.A.")
        repo.guardar(org1)
        repo.guardar(org2)
        db_session.commit()

        todas = repo.listar_todas()
        assert len(todas) == 2
        assert todas[0].nombre == "Alfa S.A."
        assert todas[1].nombre == "Beta S.A."


class TestPlantaRepository:
    """Pruebas del repositorio MySQLPlantasRepository y sincronización de layout."""

    def test_guardar_y_recuperar_planta_completa(self, db_session: Session):
        # Crear organizacion previa
        repo_org = MySQLOrganizacionesRepository(db_session)
        repo_org.guardar(Organizacion(id="org_1", nombre="Org 1"))
        db_session.add(DeviceModel(id="PM_HORNOS_1", facility_id=None, device_uid="PM_HORNOS_1", name="Medidor 1"))
        db_session.commit()

        repo_planta = MySQLPlantasRepository(db_session)
        planta = Planta(
            id="planta_1",
            organizacion_id="org_1",
            nombre="Planta Avellaneda",
            direccion="Av. Mitre 500",
            latitud=-34.66,
            longitud=-58.36,
        )

        zona = ZonaPlanta(
            id="zona_hornos",
            nombre="Nave Hornos",
            posicion=CoordenadasPlano2D(10.0, 20.0),
            dimension=DimensionPlano2D(30.0, 40.0),
        )
        planta.agregar_zona(zona)
        planta.posicionar_dispositivo(
            device_id="PM_HORNOS_1",
            posicion=CoordenadasPlano2D(15.0, 25.0),
            zona_id="zona_hornos",
            layout_id="lay_1",
        )

        repo_planta.guardar(planta)
        db_session.commit()

        recuperada = repo_planta.obtener_por_id("planta_1")
        assert recuperada is not None
        assert recuperada.nombre == "Planta Avellaneda"
        assert recuperada.slug == "planta-avellaneda"
        assert len(recuperada.zonas) == 1
        assert recuperada.zonas[0].nombre == "Nave Hornos"
        assert recuperada.zonas[0].posicion.x == 10.0
        assert len(recuperada.dispositivos_layout) == 1
        assert recuperada.dispositivos_layout[0].device_id == "PM_HORNOS_1"

    def test_actualizar_planta_sincroniza_eliminacion_hijas(self, db_session: Session):
        repo_org = MySQLOrganizacionesRepository(db_session)
        repo_org.guardar(Organizacion(id="org_1", nombre="Org 1"))
        db_session.add(DeviceModel(id="PM_HORNOS_1", facility_id=None, device_uid="PM_HORNOS_1", name="Medidor 1"))
        db_session.commit()

        repo_planta = MySQLPlantasRepository(db_session)
        planta = Planta(id="p1", organizacion_id="org_1", nombre="Planta Norte")
        planta.agregar_zona(
            ZonaPlanta(
                id="z1",
                nombre="Zona A",
                posicion=CoordenadasPlano2D(0.0, 0.0),
                dimension=DimensionPlano2D(10.0, 10.0),
            )
        )
        repo_planta.guardar(planta)
        db_session.commit()

        # Mutación: eliminar zona
        planta.eliminar_zona("z1")
        repo_planta.guardar(planta)
        db_session.commit()

        recuperada = repo_planta.obtener_por_id("p1")
        assert recuperada is not None
        assert len(recuperada.zonas) == 0

    def test_obtener_por_slug(self, db_session: Session):
        repo_org = MySQLOrganizacionesRepository(db_session)
        repo_org.guardar(Organizacion(id="org_1", nombre="Org 1"))
        db_session.add(DeviceModel(id="PM_HORNOS_1", facility_id=None, device_uid="PM_HORNOS_1", name="Medidor 1"))
        db_session.commit()

        repo_planta = MySQLPlantasRepository(db_session)
        planta = Planta(id="p_slug", organizacion_id="org_1", nombre="Planta San Justo")
        repo_planta.guardar(planta)
        db_session.commit()

        encontrada = repo_planta.obtener_por_slug("planta-san-justo")
        assert encontrada is not None
        assert encontrada.id == "p_slug"


class TestActivoUnifilarRepository:
    """Pruebas del repositorio MySQLActivoUnifilarRepository."""

    def test_guardar_y_obtener_activo(self, db_session: Session):
        repo_org = MySQLOrganizacionesRepository(db_session)
        repo_org.guardar(Organizacion(id="org_1", nombre="Org"))
        repo_planta = MySQLPlantasRepository(db_session)
        repo_planta.guardar(Planta(id="planta_1", organizacion_id="org_1", nombre="Planta"))
        db_session.commit()

        repo_activo = MySQLActivoUnifilarRepository(db_session)
        activo = ActivoUnifilar(
            id="act_tgbt",
            planta_id="planta_1",
            nombre="TGBT Principal",
            tipo=TipoActivoElectrico.TGBT,
            tension_nominal=TensionNominal(380.0),
            potencia_nominal_kw=500.0,
            capacidad_nominal_kva=630.0,
            uso_significativo=True,
            orden=1,
        )

        repo_activo.guardar(activo)
        db_session.commit()

        recuperado = repo_activo.obtener_por_id("act_tgbt")
        assert recuperado is not None
        assert recuperado.nombre == "TGBT Principal"
        assert recuperado.tipo == TipoActivoElectrico.TGBT
        assert recuperado.tension_nominal.voltios == 380.0
        assert recuperado.uso_significativo is True

    def test_eliminar_activo(self, db_session: Session):
        repo_org = MySQLOrganizacionesRepository(db_session)
        repo_org.guardar(Organizacion(id="org_1", nombre="Org"))
        repo_planta = MySQLPlantasRepository(db_session)
        repo_planta.guardar(Planta(id="planta_1", organizacion_id="org_1", nombre="Planta"))
        db_session.commit()

        repo_activo = MySQLActivoUnifilarRepository(db_session)
        activo = ActivoUnifilar(
            id="act_eliminar",
            planta_id="planta_1",
            nombre="Eliminar",
            tipo=TipoActivoElectrico.MAQUINA,
            tension_nominal=TensionNominal(380.0),
        )
        repo_activo.guardar(activo)
        db_session.commit()

        repo_activo.eliminar("act_eliminar")
        db_session.commit()

        assert repo_activo.obtener_por_id("act_eliminar") is None


class TestMySQLUnitOfWork:
    """Pruebas de la atomicidad transaccional de MySQLUnitOfWork."""

    def test_uow_commit_exitoso(self, db_session: Session):
        uow = MySQLUnitOfWork(db_session)
        with uow:
            uow.organizaciones.guardar(Organizacion(id="org_uow", nombre="Org UoW"))
            uow.plantas.guardar(Planta(id="planta_uow", organizacion_id="org_uow", nombre="Planta UoW"))
            uow.commit()

        # Verificar en nueva consulta
        recuperada = db_session.get(Base.registry._class_registry["OrganizationModel"], "org_uow")
        assert recuperada is not None

    def test_uow_rollback_automatico_ante_excepcion(self, db_session: Session):
        uow = MySQLUnitOfWork(db_session)
        with pytest.raises(ValueError):
            with uow:
                uow.organizaciones.guardar(Organizacion(id="org_abort", nombre="Org Abort"))
                raise ValueError("Fallo inducido")

        # Verificar que no se persistió
        recuperada = db_session.get(Base.registry._class_registry["OrganizationModel"], "org_abort")
        assert recuperada is None
