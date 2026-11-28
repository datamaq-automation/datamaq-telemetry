"""src/infrastructure/sqlalchemy/topologia_mappers.py — Data Mappers puros entre modelos SQLAlchemy y Agregados de Dominio."""

from __future__ import annotations

from decimal import Decimal
from typing import ClassVar

from sqlalchemy.orm import Session

from src.domain.topologia.entities import (
    ActivoUnifilar,
    DispositivoLayout,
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
from src.infrastructure.sqlalchemy.activos_unifilar_models import ActivoUnifilarModel
from src.infrastructure.sqlalchemy.models import FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.models_layout import (
    FacilityDeviceLayoutModel,
    FacilityZoneModel,
)


class OrganizacionDataMapper:
    """Traductor bidireccional entre OrganizationModel (ORM) y el Agregado Organizacion (Dominio)."""

    @staticmethod
    def to_domain(model: OrganizationModel) -> Organizacion:
        cuit_vo = CUIT(model.cuit) if model.cuit else None
        email_vo = EmailContacto(model.email_contacto) if model.email_contacto else None
        return Organizacion(
            id=model.id,
            nombre=model.nombre or f"Organizacion {model.id}",
            cuit=cuit_vo,
            email_contacto=email_vo,
            telefono_contacto=model.telefono_contacto,
            es_cooperativa=bool(model.es_cooperativa),
            creado_en=model.created_at,
            actualizado_en=model.updated_at,
        )

    @staticmethod
    def to_model(entity: Organizacion) -> OrganizationModel:
        return OrganizationModel(
            id=entity.id,
            nombre=entity.nombre,
            cuit=entity.cuit.valor if entity.cuit else None,
            email_contacto=str(entity.email_contacto) if entity.email_contacto else None,
            telefono_contacto=entity.telefono_contacto,
            es_cooperativa=entity.es_cooperativa,
            created_at=entity.creado_en,
            updated_at=entity.actualizado_en,
        )

    @staticmethod
    def update_model(model: OrganizationModel, entity: Organizacion) -> None:
        model.nombre = entity.nombre
        model.cuit = entity.cuit.valor if entity.cuit else None
        model.email_contacto = str(entity.email_contacto) if entity.email_contacto else None
        model.telefono_contacto = entity.telefono_contacto
        model.es_cooperativa = entity.es_cooperativa
        model.updated_at = entity.actualizado_en


class PlantaDataMapper:
    """Traductor bidireccional entre FacilityModel (ORM) y la Raíz de Agregado Planta (Dominio)."""

    @staticmethod
    def to_domain(model: FacilityModel) -> Planta:
        zonas: list[ZonaPlanta] = []
        for z in model.zones:
            zonas.append(
                ZonaPlanta(
                    id=z.id,
                    nombre=z.nombre,
                    posicion=CoordenadasPlano2D(z.posicion_x, z.posicion_y),
                    dimension=DimensionPlano2D(z.ancho, z.alto),
                )
            )

        dispositivos: list[DispositivoLayout] = []
        for d in model.device_layouts:
            dispositivos.append(
                DispositivoLayout(
                    id=d.id,
                    device_id=d.device_id,
                    posicion=CoordenadasPlano2D(d.posicion_x, d.posicion_y),
                    zona_id=d.zona_id,
                )
            )

        lat = float(model.latitude) if model.latitude is not None else None
        lon = float(model.longitude) if model.longitude is not None else None

        return Planta(
            id=model.id,
            organizacion_id=model.organization_id,
            nombre=model.name or f"Planta {model.id}",
            direccion=model.address,
            latitud=lat,
            longitud=lon,
            layout_svg_url=model.layout_svg_url,
            zonas=zonas,
            dispositivos_layout=dispositivos,
            creado_en=model.created_at,
            actualizado_en=model.updated_at,
        )

    @staticmethod
    def to_model(entity: Planta) -> FacilityModel:
        model = FacilityModel(
            id=entity.id,
            organization_id=entity.organizacion_id,
            name=entity.nombre,
            address=entity.direccion,
            latitude=Decimal(str(entity.latitud)) if entity.latitud is not None else None,
            longitude=Decimal(str(entity.longitud)) if entity.longitud is not None else None,
            layout_svg_url=entity.layout_svg_url,
            created_at=entity.creado_en,
            updated_at=entity.actualizado_en,
        )

        for z in entity.zonas:
            model.zones.append(
                FacilityZoneModel(
                    id=z.id,
                    facility_id=entity.id,
                    nombre=z.nombre,
                    posicion_x=z.posicion.x,
                    posicion_y=z.posicion.y,
                    ancho=z.dimension.ancho,
                    alto=z.dimension.alto,
                    created_at=entity.creado_en,
                    updated_at=entity.actualizado_en,
                )
            )

        for d in entity.dispositivos_layout:
            model.device_layouts.append(
                FacilityDeviceLayoutModel(
                    id=d.id,
                    facility_id=entity.id,
                    device_id=d.device_id,
                    zona_id=d.zona_id,
                    posicion_x=d.posicion.x,
                    posicion_y=d.posicion.y,
                    created_at=entity.creado_en,
                    updated_at=entity.actualizado_en,
                )
            )

        return model

    @staticmethod
    def update_model(model: FacilityModel, entity: Planta, session: Session) -> None:
        model.name = entity.nombre
        model.address = entity.direccion
        model.latitude = Decimal(str(entity.latitud)) if entity.latitud is not None else None
        model.longitude = Decimal(str(entity.longitud)) if entity.longitud is not None else None
        model.layout_svg_url = entity.layout_svg_url
        model.updated_at = entity.actualizado_en

        # 1. Sincronizar Zonas (crear, actualizar o eliminar)
        zonas_actuales = {z.id: z for z in model.zones}
        zonas_entidad = {z.id: z for z in entity.zonas}

        # Eliminar las zonas que ya no existen en la entidad
        for z_id, z_model in list(zonas_actuales.items()):
            if z_id not in zonas_entidad:
                model.zones.remove(z_model)
                session.delete(z_model)

        # Actualizar o agregar zonas
        for z_ent in entity.zonas:
            if z_ent.id in zonas_actuales:
                z_mod = zonas_actuales[z_ent.id]
                z_mod.nombre = z_ent.nombre
                z_mod.posicion_x = z_ent.posicion.x
                z_mod.posicion_y = z_ent.posicion.y
                z_mod.ancho = z_ent.dimension.ancho
                z_mod.alto = z_ent.dimension.alto
                z_mod.updated_at = entity.actualizado_en
            else:
                nueva_zona = FacilityZoneModel(
                    id=z_ent.id,
                    facility_id=entity.id,
                    nombre=z_ent.nombre,
                    posicion_x=z_ent.posicion.x,
                    posicion_y=z_ent.posicion.y,
                    ancho=z_ent.dimension.ancho,
                    alto=z_ent.dimension.alto,
                    created_at=entity.actualizado_en,
                    updated_at=entity.actualizado_en,
                )
                model.zones.append(nueva_zona)

        # 2. Sincronizar Dispositivos Layout
        layouts_actuales = {d.id: d for d in model.device_layouts}
        layouts_entidad = {d.id: d for d in entity.dispositivos_layout}

        for d_id, d_model in list(layouts_actuales.items()):
            if d_id not in layouts_entidad:
                model.device_layouts.remove(d_model)
                session.delete(d_model)

        for d_ent in entity.dispositivos_layout:
            if d_ent.id in layouts_actuales:
                d_mod = layouts_actuales[d_ent.id]
                d_mod.device_id = d_ent.device_id
                d_mod.zona_id = d_ent.zona_id
                d_mod.posicion_x = d_ent.posicion.x
                d_mod.posicion_y = d_ent.posicion.y
                d_mod.updated_at = entity.actualizado_en
            else:
                nuevo_lay = FacilityDeviceLayoutModel(
                    id=d_ent.id,
                    facility_id=entity.id,
                    device_id=d_ent.device_id,
                    zona_id=d_ent.zona_id,
                    posicion_x=d_ent.posicion.x,
                    posicion_y=d_ent.posicion.y,
                    created_at=entity.actualizado_en,
                    updated_at=entity.actualizado_en,
                )
                model.device_layouts.append(nuevo_lay)


class ActivoUnifilarTopologiaDataMapper:
    """Traductor bidireccional entre ActivoUnifilarModel (ORM) y ActivoUnifilar (Dominio de Topología)."""

    _TIPO_MAP_A_DOMINIO: ClassVar[dict[str, TipoActivoElectrico]] = {
        "ACOMETIDA": TipoActivoElectrico.ACOMETIDA,
        "TRANSFORMADOR": TipoActivoElectrico.TRANSFORMADOR,
        "TGBT": TipoActivoElectrico.TGBT,
        "TABLERO_SECCIONAL": TipoActivoElectrico.TABLERO_SECCIONAL,
        "MAQUINA": TipoActivoElectrico.MAQUINA,
        "LINEA": TipoActivoElectrico.LINEA_DISTRIBUCION,
        "LINEA_DISTRIBUCION": TipoActivoElectrico.LINEA_DISTRIBUCION,
        "BANCO_CAPACITORES": TipoActivoElectrico.BANCO_CAPACITORES,
        "CARGA_VIRTUAL": TipoActivoElectrico.MAQUINA,
    }

    @classmethod
    def to_domain(cls, model: ActivoUnifilarModel) -> ActivoUnifilar:
        tipo_enum = cls._TIPO_MAP_A_DOMINIO.get(model.tipo, TipoActivoElectrico.TABLERO_SECCIONAL)
        tension_vo = TensionNominal(model.tension_nominal_v)

        return ActivoUnifilar(
            id=model.id,
            planta_id=model.planta_id,
            nombre=model.nombre,
            tipo=tipo_enum,
            tension_nominal=tension_vo,
            parent_id=model.parent_id,
            device_id=model.device_id,
            potencia_nominal_kw=float(model.potencia_nominal_kw) if model.potencia_nominal_kw is not None else None,
            capacidad_nominal_kva=(
                float(model.capacidad_nominal_kva) if model.capacidad_nominal_kva is not None else None
            ),
            categoria_uso=model.categoria_uso,
            uso_significativo=bool(model.uso_significativo),
            orden=int(model.orden),
            creado_en=model.creado_en,
            actualizado_en=model.actualizado_en,
        )

    @classmethod
    def to_model(cls, entity: ActivoUnifilar) -> ActivoUnifilarModel:
        tipo_str = entity.tipo.value
        # Si el enum en DB espera LINEA en vez de LINEA_DISTRIBUCION
        if tipo_str == "LINEA_DISTRIBUCION":
            tipo_str = "LINEA"

        return ActivoUnifilarModel(
            id=entity.id,
            planta_id=entity.planta_id,
            nombre=entity.nombre,
            tipo=tipo_str,
            parent_id=entity.parent_id,
            device_id=entity.device_id,
            tension_nominal_v=entity.tension_nominal.voltios,
            potencia_nominal_kw=entity.potencia_nominal_kw,
            capacidad_nominal_kva=entity.capacidad_nominal_kva,
            categoria_uso=entity.categoria_uso,
            uso_significativo=entity.uso_significativo,
            orden=entity.orden,
            creado_en=entity.creado_en,
            actualizado_en=entity.actualizado_en,
        )

    @classmethod
    def update_model(cls, model: ActivoUnifilarModel, entity: ActivoUnifilar) -> None:
        tipo_str = entity.tipo.value
        if tipo_str == "LINEA_DISTRIBUCION":
            tipo_str = "LINEA"

        model.nombre = entity.nombre
        model.tipo = tipo_str
        model.parent_id = entity.parent_id
        model.device_id = entity.device_id
        model.tension_nominal_v = entity.tension_nominal.voltios
        model.potencia_nominal_kw = entity.potencia_nominal_kw
        model.capacidad_nominal_kva = entity.capacidad_nominal_kva
        model.categoria_uso = entity.categoria_uso
        model.uso_significativo = entity.uso_significativo
        model.orden = entity.orden
        model.actualizado_en = entity.actualizado_en
