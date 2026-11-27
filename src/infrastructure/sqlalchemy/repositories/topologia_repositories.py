"""src/infrastructure/sqlalchemy/repositories/topologia_repositories.py — Repositorios SQLAlchemy implementando puertos de topología."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from src.domain.topologia.entities import ActivoUnifilar, Organizacion, Planta
from src.domain.topologia.ports import (
    ActivoUnifilarRepositoryPort,
    OrganizacionRepositoryPort,
    PlantaRepositoryPort,
)
from src.domain.topologia.value_objects import CUIT
from src.infrastructure.sqlalchemy.activos_unifilar_models import ActivoUnifilarModel
from src.infrastructure.sqlalchemy.models import FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.topologia_mappers import (
    ActivoUnifilarTopologiaDataMapper,
    OrganizacionDataMapper,
    PlantaDataMapper,
)


class MySQLOrganizacionesRepository(OrganizacionRepositoryPort):
    """Repositorio SQLAlchemy para persistencia y recuperación del Agregado Organizacion."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._mapper = OrganizacionDataMapper

    def guardar(self, organizacion: Organizacion) -> None:
        modelo = self._session.get(OrganizationModel, organizacion.id)
        if modelo:
            self._mapper.update_model(modelo, organizacion)
        else:
            self._session.add(self._mapper.to_model(organizacion))

    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        modelo = self._session.get(OrganizationModel, organizacion_id)
        return self._mapper.to_domain(modelo) if modelo else None

    def obtener_por_cuit(self, cuit: CUIT) -> Organizacion | None:
        stmt = select(OrganizationModel).where(OrganizationModel.cuit == cuit.valor)
        modelo = self._session.scalars(stmt).first()
        return self._mapper.to_domain(modelo) if modelo else None

    def listar_todas(self) -> list[Organizacion]:
        stmt = select(OrganizationModel).order_by(OrganizationModel.nombre.asc())
        modelos = self._session.scalars(stmt).all()
        return [self._mapper.to_domain(m) for m in modelos]


class MySQLPlantasRepository(PlantaRepositoryPort):
    """Repositorio SQLAlchemy para la Raíz de Agregado Planta y sus entidades hijas (zonas y layouts)."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._mapper = PlantaDataMapper

    def guardar(self, planta: Planta) -> None:
        stmt = (
            select(FacilityModel)
            .where(FacilityModel.id == planta.id)
            .options(selectinload(FacilityModel.zones), selectinload(FacilityModel.device_layouts))
        )
        modelo = self._session.scalars(stmt).first()
        if modelo:
            self._mapper.update_model(modelo, planta, self._session)
        else:
            self._session.add(self._mapper.to_model(planta))

    def obtener_por_id(self, planta_id: str) -> Planta | None:
        stmt = (
            select(FacilityModel)
            .where(FacilityModel.id == planta_id)
            .options(selectinload(FacilityModel.zones), selectinload(FacilityModel.device_layouts))
        )
        modelo = self._session.scalars(stmt).first()
        return self._mapper.to_domain(modelo) if modelo else None

    def obtener_por_slug(self, slug: str) -> Planta | None:
        stmt = select(FacilityModel).options(
            selectinload(FacilityModel.zones), selectinload(FacilityModel.device_layouts)
        )
        modelos = self._session.scalars(stmt).all()
        for m in modelos:
            planta = self._mapper.to_domain(m)
            if planta.slug == slug:
                return planta
        return None

    def listar_por_organizacion(self, organizacion_id: str) -> list[Planta]:
        stmt = (
            select(FacilityModel)
            .where(FacilityModel.organization_id == organizacion_id)
            .options(selectinload(FacilityModel.zones), selectinload(FacilityModel.device_layouts))
            .order_by(FacilityModel.name.asc())
        )
        modelos = self._session.scalars(stmt).all()
        return [self._mapper.to_domain(m) for m in modelos]


class MySQLActivoUnifilarRepository(ActivoUnifilarRepositoryPort):
    """Repositorio SQLAlchemy para Activos Unifilares en la jerarquía eléctrica."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._mapper = ActivoUnifilarTopologiaDataMapper

    def guardar(self, activo: ActivoUnifilar) -> None:
        modelo = self._session.get(ActivoUnifilarModel, activo.id)
        if modelo:
            self._mapper.update_model(modelo, activo)
        else:
            self._session.add(self._mapper.to_model(activo))

    def obtener_por_id(self, activo_id: str) -> ActivoUnifilar | None:
        modelo = self._session.get(ActivoUnifilarModel, activo_id)
        return self._mapper.to_domain(modelo) if modelo else None

    def listar_por_planta(self, planta_id: str) -> list[ActivoUnifilar]:
        stmt = (
            select(ActivoUnifilarModel)
            .where(ActivoUnifilarModel.planta_id == planta_id)
            .order_by(ActivoUnifilarModel.orden.asc(), ActivoUnifilarModel.nombre.asc())
        )
        modelos = self._session.scalars(stmt).all()
        return [self._mapper.to_domain(m) for m in modelos]

    def eliminar(self, activo_id: str) -> None:
        modelo = self._session.get(ActivoUnifilarModel, activo_id)
        if modelo:
            self._session.delete(modelo)
