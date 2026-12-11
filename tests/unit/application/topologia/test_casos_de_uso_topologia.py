"""tests/unit/application/topologia/test_casos_de_uso_topologia.py — Pruebas unitarias de Casos de Uso y Unit of Work en memoria."""

from __future__ import annotations

import pytest

from src.application.dtos.topologia_dtos import (
    ConsultarEstructuraPlantaDTO,
    DispositivoLayoutDTO,
    ModificarLayoutPlantaDTO,
    RegistrarOrganizacionDTO,
    RegistrarPlantaDTO,
    ZonaPlantaDTO,
)
from src.application.use_cases.topologia.casos_de_uso import (
    ConsultarEstructuraPlantaUseCase,
    ModificarLayoutPlantaUseCase,
    RegistrarOrganizacionUseCase,
    RegistrarPlantaUseCase,
)
from src.domain.topologia.entities import ActivoUnifilar, Organizacion, Planta
from src.domain.topologia.exceptions import (
    CoordenadasInvalidasError,
    CuitInvalidoError,
    EmailInvalidoError,
    OrganizacionDuplicadaError,
    OrganizacionNoEncontradaError,
    PlantaDuplicadaError,
    PlantaNoEncontradaError,
)
from src.domain.topologia.ports import (
    ActivoUnifilarRepositoryPort,
    OrganizacionRepositoryPort,
    PlantaRepositoryPort,
    UnitOfWorkPort,
)
from src.domain.topologia.value_objects import (
    CUIT,
    TensionNominal,
    TipoActivoElectrico,
)


class FakeOrganizacionRepository(OrganizacionRepositoryPort):
    """Repositorio fake en memoria para Organizaciones."""

    def __init__(self) -> None:
        self.items: dict[str, Organizacion] = {}

    def guardar(self, organizacion: Organizacion) -> None:
        self.items[organizacion.id] = organizacion

    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        return self.items.get(organizacion_id)

    def obtener_por_cuit(self, cuit: CUIT) -> Organizacion | None:
        for org in self.items.values():
            if org.cuit and org.cuit == cuit:
                return org
        return None

    def listar_todas(self) -> list[Organizacion]:
        return list(self.items.values())


class FakePlantaRepository(PlantaRepositoryPort):
    """Repositorio fake en memoria para Plantas."""

    def __init__(self) -> None:
        self.items: dict[str, Planta] = {}

    def guardar(self, planta: Planta) -> None:
        self.items[planta.id] = planta

    def obtener_por_id(self, planta_id: str) -> Planta | None:
        return self.items.get(planta_id)

    def obtener_por_slug(self, slug: str) -> Planta | None:
        for p in self.items.values():
            if p.slug == slug:
                return p
        return None

    def listar_por_organizacion(self, organizacion_id: str) -> list[Planta]:
        return [p for p in self.items.values() if p.organizacion_id == organizacion_id]


class FakeActivoUnifilarRepository(ActivoUnifilarRepositoryPort):
    """Repositorio fake en memoria para Activos Unifilares."""

    def __init__(self) -> None:
        self.items: dict[str, ActivoUnifilar] = {}

    def guardar(self, activo: ActivoUnifilar) -> None:
        self.items[activo.id] = activo

    def obtener_por_id(self, activo_id: str) -> ActivoUnifilar | None:
        return self.items.get(activo_id)

    def listar_por_planta(self, planta_id: str) -> list[ActivoUnifilar]:
        return [a for a in self.items.values() if a.planta_id == planta_id]

    def eliminar(self, activo_id: str) -> None:
        self.items.pop(activo_id, None)


class FakeUnitOfWork(UnitOfWorkPort):
    """Implementación fake de UnitOfWork con banderas de commit y rollback."""

    def __init__(self) -> None:
        self.organizaciones = FakeOrganizacionRepository()
        self.plantas = FakePlantaRepository()
        self.activos_unifilar = FakeActivoUnifilarRepository()
        self.committed = False
        self.rolled_back = False
        self.in_transaction = False

    def __enter__(self) -> FakeUnitOfWork:
        self.in_transaction = True
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: object | None,
    ) -> None:
        self.in_transaction = False
        if exc_type is not None:
            self.rollback()

    def commit(self) -> None:
        self.committed = True

    def rollback(self) -> None:
        self.rolled_back = True


@pytest.fixture
def fake_uow() -> FakeUnitOfWork:
    return FakeUnitOfWork()


class TestRegistrarOrganizacionUseCase:
    """Pruebas del caso de uso RegistrarOrganizacionUseCase."""

    def test_registro_exitoso_completo(self, fake_uow: FakeUnitOfWork):
        use_case = RegistrarOrganizacionUseCase(fake_uow)
        dto = RegistrarOrganizacionDTO(
            id="org_durax",
            nombre="Cristal Avellaneda",
            cuit="30-00000015-5",
            email_contacto="energia@cliente-alfa.example",
            telefono_contacto="+54 11 4200-1234",
            es_cooperativa=True,
        )

        res = use_case.ejecutar(dto)

        assert res.id == "org_durax"
        assert res.nombre == "Cristal Avellaneda"
        assert res.cuit == "30-00000015-5"
        assert res.email_contacto == "energia@cliente-alfa.example"
        assert res.es_cooperativa is True
        assert fake_uow.committed is True
        assert fake_uow.organizaciones.obtener_por_id("org_durax") is not None

    def test_falla_id_duplicado(self, fake_uow: FakeUnitOfWork):
        use_case = RegistrarOrganizacionUseCase(fake_uow)
        dto = RegistrarOrganizacionDTO(id="org_1", nombre="Org 1")
        use_case.ejecutar(dto)

        with pytest.raises(OrganizacionDuplicadaError, match="ya existe"):
            use_case.ejecutar(dto)

    def test_falla_cuit_duplicado(self, fake_uow: FakeUnitOfWork):
        use_case = RegistrarOrganizacionUseCase(fake_uow)
        dto1 = RegistrarOrganizacionDTO(id="org_1", nombre="Org 1", cuit="30-00000015-5")
        dto2 = RegistrarOrganizacionDTO(id="org_2", nombre="Org 2", cuit="30000000155")
        use_case.ejecutar(dto1)

        with pytest.raises(OrganizacionDuplicadaError, match="Ya existe una organización registrada con el CUIT"):
            use_case.ejecutar(dto2)

    def test_falla_cuit_invalido_y_hace_rollback(self, fake_uow: FakeUnitOfWork):
        use_case = RegistrarOrganizacionUseCase(fake_uow)
        dto = RegistrarOrganizacionDTO(id="org_bad", nombre="Org Bad", cuit="11-11111111-1")

        with pytest.raises(CuitInvalidoError):
            use_case.ejecutar(dto)

        assert fake_uow.rolled_back is True
        assert fake_uow.committed is False
        assert fake_uow.organizaciones.obtener_por_id("org_bad") is None

    def test_falla_email_invalido(self, fake_uow: FakeUnitOfWork):
        use_case = RegistrarOrganizacionUseCase(fake_uow)
        dto = RegistrarOrganizacionDTO(id="org_bad_email", nombre="Org", email_contacto="no_es_un_email")

        with pytest.raises(EmailInvalidoError):
            use_case.ejecutar(dto)

        assert fake_uow.rolled_back is True


class TestRegistrarPlantaUseCase:
    """Pruebas del caso de uso RegistrarPlantaUseCase."""

    def test_registro_exitoso_planta(self, fake_uow: FakeUnitOfWork):
        # Setup: crear organizacion previa
        org = Organizacion(id="org_1", nombre="Empresa Madre")
        fake_uow.organizaciones.guardar(org)

        use_case = RegistrarPlantaUseCase(fake_uow)
        dto = RegistrarPlantaDTO(
            id="planta_avellaneda",
            organizacion_id="org_1",
            nombre="Planta Avellaneda",
            direccion="Av. Mitre 1234",
        )

        res = use_case.ejecutar(dto)

        assert res.id == "planta_avellaneda"
        assert res.organizacion_id == "org_1"
        assert res.slug == "planta-avellaneda"
        assert fake_uow.committed is True

    def test_falla_si_organizacion_no_existe(self, fake_uow: FakeUnitOfWork):
        use_case = RegistrarPlantaUseCase(fake_uow)
        dto = RegistrarPlantaDTO(id="planta_1", organizacion_id="org_inexistente", nombre="Planta 1")

        with pytest.raises(OrganizacionNoEncontradaError):
            use_case.ejecutar(dto)

    def test_falla_id_planta_duplicado(self, fake_uow: FakeUnitOfWork):
        org = Organizacion(id="org_1", nombre="Empresa Madre")
        fake_uow.organizaciones.guardar(org)

        use_case = RegistrarPlantaUseCase(fake_uow)
        dto = RegistrarPlantaDTO(id="p1", organizacion_id="org_1", nombre="Planta Norte")
        use_case.ejecutar(dto)

        with pytest.raises(PlantaDuplicadaError, match="ya existe"):
            use_case.ejecutar(dto)


class TestModificarLayoutPlantaUseCase:
    """Pruebas de modificación de layout y zonas gobernadas por la Planta."""

    def test_modificacion_layout_exitosa(self, fake_uow: FakeUnitOfWork):
        planta = Planta(id="p1", organizacion_id="org_1", nombre="Planta Central")
        fake_uow.plantas.guardar(planta)

        use_case = ModificarLayoutPlantaUseCase(fake_uow)
        dto = ModificarLayoutPlantaDTO(
            planta_id="p1",
            zonas=[
                ZonaPlantaDTO(id="z1", nombre="Nave Hornos", x=10.0, y=20.0, ancho=30.0, alto=40.0),
            ],
            dispositivos=[
                DispositivoLayoutDTO(id="lay_1", device_id="PM_1", x=15.0, y=25.0, zona_id="z1"),
            ],
        )

        res = use_case.ejecutar(dto)

        assert res.cantidad_zonas == 1
        assert res.cantidad_dispositivos == 1
        assert fake_uow.committed is True

    def test_falla_coordenadas_invalidas_con_rollback(self, fake_uow: FakeUnitOfWork):
        planta = Planta(id="p1", organizacion_id="org_1", nombre="Planta Central")
        fake_uow.plantas.guardar(planta)

        use_case = ModificarLayoutPlantaUseCase(fake_uow)
        dto = ModificarLayoutPlantaDTO(
            planta_id="p1",
            zonas=[
                ZonaPlantaDTO(id="z_bad", nombre="Zona Invalida", x=150.0, y=0.0, ancho=10.0, alto=10.0),
            ],
        )

        with pytest.raises(CoordenadasInvalidasError):
            use_case.ejecutar(dto)

        assert fake_uow.rolled_back is True


class TestConsultarEstructuraPlantaUseCase:
    """Pruebas de la consulta agregada de estructura de planta y unifilar."""

    def test_consulta_estructura_completa(self, fake_uow: FakeUnitOfWork):
        planta = Planta(id="p1", organizacion_id="org_1", nombre="Planta Central")
        fake_uow.plantas.guardar(planta)

        activo = ActivoUnifilar(
            id="act_trafo_1",
            planta_id="p1",
            nombre="Trafo Principal 13.2/0.4kV",
            tipo=TipoActivoElectrico.TRANSFORMADOR,
            tension_nominal=TensionNominal(13200.0),
            potencia_nominal_kw=800.0,
            capacidad_nominal_kva=1000.0,
            uso_significativo=True,
        )
        fake_uow.activos_unifilar.guardar(activo)

        use_case = ConsultarEstructuraPlantaUseCase(fake_uow)
        res = use_case.ejecutar(ConsultarEstructuraPlantaDTO(planta_id="p1"))

        assert res.planta.id == "p1"
        assert len(res.activos_unifilar) == 1
        assert res.activos_unifilar[0].id == "act_trafo_1"
        assert res.activos_unifilar[0].tipo == "TRANSFORMADOR"
        assert res.activos_unifilar[0].uso_significativo is True

    def test_falla_si_planta_inexistente(self, fake_uow: FakeUnitOfWork):
        use_case = ConsultarEstructuraPlantaUseCase(fake_uow)
        with pytest.raises(PlantaNoEncontradaError):
            use_case.ejecutar(ConsultarEstructuraPlantaDTO(planta_id="inexistente"))
