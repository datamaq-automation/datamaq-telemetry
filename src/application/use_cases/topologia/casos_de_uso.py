"""src/application/use_cases/topologia/casos_de_uso.py — Casos de uso de topología orquestados con Unit of Work."""

from __future__ import annotations

from src.application.dtos.topologia_dtos import (
    ActivoUnifilarOutputDTO,
    ConsultarEstructuraPlantaDTO,
    DispositivoLayoutDTO,
    EstructuraPlantaOutputDTO,
    ModificarLayoutPlantaDTO,
    OrganizacionOutputDTO,
    PlantaOutputDTO,
    RegistrarOrganizacionDTO,
    RegistrarPlantaDTO,
    ZonaPlantaDTO,
)
from src.domain.topologia.entities import Organizacion, Planta, ZonaPlanta
from src.domain.topologia.exceptions import (
    OrganizacionDuplicadaError,
    OrganizacionNoEncontradaError,
    PlantaDuplicadaError,
    PlantaNoEncontradaError,
)
from src.domain.topologia.ports import UnitOfWorkPort
from src.domain.topologia.value_objects import (
    CUIT,
    CoordenadasPlano2D,
    DimensionPlano2D,
    EmailContacto,
)


class RegistrarOrganizacionUseCase:
    """Caso de uso para dar de alta una nueva Organización de forma transaccional."""

    def __init__(self, uow: UnitOfWorkPort) -> None:
        self._uow = uow

    def ejecutar(self, dto: RegistrarOrganizacionDTO) -> OrganizacionOutputDTO:
        """Ejecuta el registro de la organización garantizando invariantes y unicidad."""
        with self._uow:
            if self._uow.organizaciones.obtener_por_id(dto.id):
                raise OrganizacionDuplicadaError(f"La organización con ID '{dto.id}' ya existe.")

            cuit_vo = CUIT(dto.cuit) if dto.cuit else None
            if cuit_vo and self._uow.organizaciones.obtener_por_cuit(cuit_vo):
                raise OrganizacionDuplicadaError(f"Ya existe una organización registrada con el CUIT '{dto.cuit}'.")

            email_vo = EmailContacto(dto.email_contacto) if dto.email_contacto else None

            org = Organizacion(
                id=dto.id,
                nombre=dto.nombre,
                cuit=cuit_vo,
                email_contacto=email_vo,
                telefono_contacto=dto.telefono_contacto,
                es_cooperativa=dto.es_cooperativa,
            )

            self._uow.organizaciones.guardar(org)
            self._uow.commit()

            return OrganizacionOutputDTO(
                id=org.id,
                nombre=org.nombre,
                cuit=str(org.cuit) if org.cuit else None,
                email_contacto=str(org.email_contacto) if org.email_contacto else None,
                telefono_contacto=org.telefono_contacto,
                es_cooperativa=org.es_cooperativa,
                creado_en=org.creado_en,
                actualizado_en=org.actualizado_en,
            )


class RegistrarPlantaUseCase:
    """Caso de uso para registrar una nueva Planta asociada a una Organización."""

    def __init__(self, uow: UnitOfWorkPort) -> None:
        self._uow = uow

    def ejecutar(self, dto: RegistrarPlantaDTO) -> PlantaOutputDTO:
        """Registra una nueva planta verificando existencia de la organización y unicidad."""
        with self._uow:
            org = self._uow.organizaciones.obtener_por_id(dto.organizacion_id)
            if not org:
                raise OrganizacionNoEncontradaError(f"Organización '{dto.organizacion_id}' no encontrada.")

            if self._uow.plantas.obtener_por_id(dto.id):
                raise PlantaDuplicadaError(f"La planta con ID '{dto.id}' ya existe.")

            planta = Planta(
                id=dto.id,
                organizacion_id=dto.organizacion_id,
                nombre=dto.nombre,
                slug=dto.slug,
                direccion=dto.direccion,
                latitud=dto.latitud,
                longitud=dto.longitud,
                layout_svg_url=dto.layout_svg_url,
            )

            planta_existente_slug = self._uow.plantas.obtener_por_slug(planta.slug)
            if planta_existente_slug:
                raise PlantaDuplicadaError(f"Ya existe una planta con el slug '{planta.slug}'.")

            self._uow.plantas.guardar(planta)
            self._uow.commit()

            return PlantaOutputDTO(
                id=planta.id,
                organizacion_id=planta.organizacion_id,
                nombre=planta.nombre,
                slug=planta.slug,
                direccion=planta.direccion,
                latitud=planta.latitud,
                longitud=planta.longitud,
                layout_svg_url=planta.layout_svg_url,
                cantidad_zonas=len(planta.zonas),
                cantidad_dispositivos=len(planta.dispositivos_layout),
            )


class ModificarLayoutPlantaUseCase:
    """Caso de uso para actualizar zonas y posicionamiento de medidores en planta."""

    def __init__(self, uow: UnitOfWorkPort) -> None:
        self._uow = uow

    def ejecutar(self, dto: ModificarLayoutPlantaDTO) -> PlantaOutputDTO:
        """Aplica mutaciones espaciales y de layout gobernadas por la raíz de agregado Planta."""
        with self._uow:
            planta = self._uow.plantas.obtener_por_id(dto.planta_id)
            if not planta:
                raise PlantaNoEncontradaError(f"Planta '{dto.planta_id}' no encontrada.")

            for z_dto in dto.zonas:
                zona = ZonaPlanta(
                    id=z_dto.id,
                    nombre=z_dto.nombre,
                    posicion=CoordenadasPlano2D(z_dto.x, z_dto.y),
                    dimension=DimensionPlano2D(z_dto.ancho, z_dto.alto),
                )
                planta.agregar_zona(zona)

            for d_dto in dto.dispositivos:
                planta.posicionar_dispositivo(
                    device_id=d_dto.device_id,
                    posicion=CoordenadasPlano2D(d_dto.x, d_dto.y),
                    zona_id=d_dto.zona_id,
                    layout_id=d_dto.id,
                )

            self._uow.plantas.guardar(planta)
            self._uow.commit()

            return PlantaOutputDTO(
                id=planta.id,
                organizacion_id=planta.organizacion_id,
                nombre=planta.nombre,
                slug=planta.slug,
                direccion=planta.direccion,
                latitud=planta.latitud,
                longitud=planta.longitud,
                layout_svg_url=planta.layout_svg_url,
                cantidad_zonas=len(planta.zonas),
                cantidad_dispositivos=len(planta.dispositivos_layout),
            )


class ConsultarEstructuraPlantaUseCase:
    """Caso de uso para consultar la estructura agregada completa de una planta."""

    def __init__(self, uow: UnitOfWorkPort) -> None:
        self._uow = uow

    def ejecutar(self, dto: ConsultarEstructuraPlantaDTO) -> EstructuraPlantaOutputDTO:
        """Recupera la planta, sus zonas, layouts y la jerarquía de activos unifilares."""
        with self._uow:
            planta = self._uow.plantas.obtener_por_id(dto.planta_id)
            if not planta:
                raise PlantaNoEncontradaError(f"Planta '{dto.planta_id}' no encontrada.")

            activos = self._uow.activos_unifilar.listar_por_planta(dto.planta_id)

            planta_dto = PlantaOutputDTO(
                id=planta.id,
                organizacion_id=planta.organizacion_id,
                nombre=planta.nombre,
                slug=planta.slug,
                direccion=planta.direccion,
                latitud=planta.latitud,
                longitud=planta.longitud,
                layout_svg_url=planta.layout_svg_url,
                cantidad_zonas=len(planta.zonas),
                cantidad_dispositivos=len(planta.dispositivos_layout),
            )

            zonas_dto = [
                ZonaPlantaDTO(
                    id=z.id,
                    nombre=z.nombre,
                    x=z.posicion.x,
                    y=z.posicion.y,
                    ancho=z.dimension.ancho,
                    alto=z.dimension.alto,
                )
                for z in planta.zonas
            ]

            dispositivos_dto = [
                DispositivoLayoutDTO(
                    id=d.id,
                    device_id=d.device_id,
                    x=d.posicion.x,
                    y=d.posicion.y,
                    zona_id=d.zona_id,
                )
                for d in planta.dispositivos_layout
            ]

            activos_dto = [
                ActivoUnifilarOutputDTO(
                    id=a.id,
                    planta_id=a.planta_id,
                    nombre=a.nombre,
                    tipo=a.tipo.value,
                    tension_nominal=str(a.tension_nominal),
                    parent_id=a.parent_id,
                    device_id=a.device_id,
                    potencia_nominal_kw=a.potencia_nominal_kw,
                    capacidad_nominal_kva=a.capacidad_nominal_kva,
                    categoria_uso=a.categoria_uso,
                    uso_significativo=a.uso_significativo,
                    orden=a.orden,
                )
                for a in activos
            ]

            return EstructuraPlantaOutputDTO(
                planta=planta_dto,
                zonas=zonas_dto,
                dispositivos=dispositivos_dto,
                activos_unifilar=activos_dto,
            )
