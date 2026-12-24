"""src/infrastructure/sqlalchemy/repositories/organizaciones_telemetria_repository.py.

Adaptador SQLAlchemy que implementa RepositorioOrganizacionesPort para desacoplar
el runtime de FastAPI y el worker MQTT de los archivos YAML locales (#330).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy import select
from sqlalchemy.orm import Session

from src.domain.sge.entities import FacturaDistribuidora
from src.domain.telemetria.entities import (
    DispositivoLayout,
    InstalacionMedidor,
    NodoUnifilar,
    Organizacion,
    Planta,
    ZonaPlanta,
    generar_slug_planta,
)
from src.domain.telemetria.ports import RepositorioOrganizacionesPort
from src.domain.telemetria.value_objects import (
    CoordenadasNodoUnifilar,
    CoordenadasZona,
    PosicionLayout,
    TipoNodoUnifilar,
)
from src.infrastructure.sqlalchemy.activos_unifilar_models import ActivoUnifilarModel
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel, OrganizationModel
from src.infrastructure.sqlalchemy.models_layout import FacilityDeviceLayoutModel, FacilityZoneModel
from src.infrastructure.sqlalchemy.repositories.facturas_distribuidora_repository import (
    MySQLFacturasDistribuidoraRepository,
)
from src.infrastructure.sqlalchemy.repositories.lineas_base_sge_repository import MySQLLineasBaseSgeRepository
from src.infrastructure.yaml.repositories.organizaciones_repository import (
    _parsear_interruptor,
    _parsear_metadatos_placa,
)


def _mapear_row_a_nodo_unifilar(r: ActivoUnifilarModel) -> NodoUnifilar:
    tipo_str = r.tipo
    tipo_enum = TipoNodoUnifilar[tipo_str] if tipo_str in TipoNodoUnifilar.__members__ else TipoNodoUnifilar.CARGA
    coords = None
    if r.posicion_x is not None and r.posicion_y is not None:
        coords = CoordenadasNodoUnifilar(
            x=float(r.posicion_x),
            y=float(r.posicion_y),
            ancho=float(r.ancho) if r.ancho is not None else None,
            orientacion=r.orientacion,
        )
    return NodoUnifilar(
        id=r.id,
        planta_id=r.planta_id,
        nombre=r.nombre,
        tipo=tipo_enum,
        tension_nominal_v=float(r.tension_nominal_v),
        parent_id=r.parent_id,
        device_id=r.device_id,
        capacidad_nominal_kva=(float(r.capacidad_nominal_kva) if r.capacidad_nominal_kva is not None else None),
        potencia_nominal_kw=(float(r.potencia_nominal_kw) if r.potencia_nominal_kw is not None else None),
        uso_significativo=bool(r.uso_significativo),
        categoria_uso=r.categoria_uso,
        orden=int(r.orden),
        categoria_tarifaria=r.categoria_tarifaria,
        distribuidora=r.distribuidora,
        esquema_potencia=r.esquema_potencia,
        capacidad_convenida_kw=(float(r.capacidad_convenida_kw) if r.capacidad_convenida_kw is not None else None),
        potencia_contratada_punta_kw=(
            float(r.potencia_contratada_punta_kw) if r.potencia_contratada_punta_kw is not None else None
        ),
        potencia_contratada_fuera_punta_kw=(
            float(r.potencia_contratada_fuera_punta_kw) if r.potencia_contratada_fuera_punta_kw is not None else None
        ),
        penalizacion_reactiva_aplica=r.penalizacion_reactiva_aplica,
        fuente_dato=r.fuente_dato,
        notas_metrologicas=r.notas_metrologicas,
        coordenadas=coords,
        metadatos_placa=(
            _parsear_metadatos_placa({"metadatos_placa": r.metadatos_placa}) if r.metadatos_placa else None
        ),
        interruptor_cabecera=(
            _parsear_interruptor({"interruptor_cabecera": r.interruptor_cabecera}) if r.interruptor_cabecera else None
        ),
        es_pasante=bool(r.es_pasante),
        creado_en=r.creado_en,
        actualizado_en=r.actualizado_en,
    )


class MySQLOrganizacionesTelemetriaRepository(RepositorioOrganizacionesPort):
    """Implementación de RepositorioOrganizacionesPort sobre base de datos relacional SQLAlchemy."""

    def __init__(self, session_or_factory: Session | Callable[[], Session]) -> None:
        self._session_or_factory = session_or_factory

    @contextmanager
    def _get_session(self) -> Iterator[Session]:
        if isinstance(self._session_or_factory, Session):
            yield self._session_or_factory
        else:
            with self._session_or_factory() as session:
                yield session

    def obtener_por_id(self, organizacion_id: str) -> Organizacion | None:
        with self._get_session() as session:
            m = session.get(OrganizationModel, organizacion_id)
            if not m:
                return None
            return Organizacion(
                id=m.id,
                nombre=str(m.nombre or ""),
                cuit=m.cuit,
                email_contacto=m.email_contacto,
                telefono_contacto=m.telefono_contacto,
                es_cooperativa=bool(m.es_cooperativa),
                creado_en=m.created_at,
                actualizado_en=m.updated_at,
            )

    def listar_organizaciones(self) -> list[Organizacion]:
        with self._get_session() as session:
            stmt = select(OrganizationModel).order_by(OrganizationModel.nombre.asc())
            rows = session.scalars(stmt).all()
            return [
                Organizacion(
                    id=m.id,
                    nombre=str(m.nombre or ""),
                    cuit=m.cuit,
                    email_contacto=m.email_contacto,
                    telefono_contacto=m.telefono_contacto,
                    es_cooperativa=bool(m.es_cooperativa),
                    creado_en=m.created_at,
                    actualizado_en=m.updated_at,
                )
                for m in rows
            ]

    def obtener_planta_por_id(self, planta_id: str) -> Planta | None:
        with self._get_session() as session:
            m = session.get(FacilityModel, planta_id)
            if not m:
                return None
            return Planta(
                id=m.id,
                organizacion_id=m.organization_id,
                nombre=m.name,
                direccion=m.address,
                latitud=float(m.latitude) if m.latitude is not None else None,
                longitud=float(m.longitude) if m.longitude is not None else None,
                layout_svg_url=m.layout_svg_url,
                slug=generar_slug_planta(m.name),
                creado_en=m.created_at,
                actualizado_en=m.updated_at,
            )

    def listar_plantas(self, organizacion_id: str | None = None) -> list[Planta]:
        with self._get_session() as session:
            stmt = select(FacilityModel)
            if organizacion_id:
                stmt = stmt.where(FacilityModel.organization_id == organizacion_id)
            stmt = stmt.order_by(FacilityModel.name.asc())
            rows = session.scalars(stmt).all()
            return [
                Planta(
                    id=m.id,
                    organizacion_id=m.organization_id,
                    nombre=m.name,
                    direccion=m.address,
                    latitud=float(m.latitude) if m.latitude is not None else None,
                    longitud=float(m.longitude) if m.longitude is not None else None,
                    layout_svg_url=m.layout_svg_url,
                    slug=generar_slug_planta(m.name),
                    creado_en=m.created_at,
                    actualizado_en=m.updated_at,
                )
                for m in rows
            ]

    def obtener_nodos_unifilar(self, planta_id: str) -> list[NodoUnifilar]:
        with self._get_session() as session:
            stmt = (
                select(ActivoUnifilarModel)
                .where(ActivoUnifilarModel.planta_id == planta_id)
                .order_by(ActivoUnifilarModel.orden.asc(), ActivoUnifilarModel.nombre.asc())
            )
            rows = session.scalars(stmt).all()
            return [_mapear_row_a_nodo_unifilar(r) for r in rows]

    def obtener_lineas_base_planta(self, planta_id: str) -> list[dict]:
        with self._get_session() as session:
            lineas = MySQLLineasBaseSgeRepository(session).listar_por_planta(planta_id)
            nombres = {n.id: n.nombre for n in self.obtener_nodos_unifilar(planta_id)} if lineas else {}
        return [
            {
                "id": lb.id,
                "nombre": lb.nombre,
                "nodo_id": lb.nodo_id,
                "nodo_nombre": nombres.get(lb.nodo_id, ""),
                "sec_referencia_kwh_unidad": lb.sec_referencia_kwh_unidad,
                "potencia_base_kw": lb.potencia_base_kw,
                "periodo_referencia_desde": lb.periodo_referencia_desde.isoformat(),
                "periodo_referencia_hasta": lb.periodo_referencia_hasta.isoformat(),
                "congelada_en": lb.congelada_en.isoformat(),
                "autorizado_por": lb.autorizado_por,
                "activa": lb.vigente,
                "tolerancia_perdidas_pct": lb.tolerancia_perdidas_pct,
            }
            for lb in lineas
        ]

    def obtener_zonas_planta(self, planta_id: str) -> list[ZonaPlanta]:
        with self._get_session() as session:
            stmt = (
                select(FacilityZoneModel)
                .where(FacilityZoneModel.facility_id == planta_id)
                .order_by(FacilityZoneModel.nombre.asc())
            )
            rows = session.scalars(stmt).all()
            return [
                ZonaPlanta(
                    id=z.id,
                    planta_id=z.facility_id,
                    nombre=z.nombre,
                    coordenadas=CoordenadasZona(
                        x_porcentaje=float(z.posicion_x),
                        y_porcentaje=float(z.posicion_y),
                        ancho_porcentaje=float(z.ancho),
                        alto_porcentaje=float(z.alto),
                    ),
                    creado_en=z.created_at,
                    actualizado_en=z.updated_at,
                )
                for z in rows
            ]

    def obtener_dispositivos_layout(self, planta_id: str) -> list[DispositivoLayout]:
        with self._get_session() as session:
            stmt = select(FacilityDeviceLayoutModel).where(FacilityDeviceLayoutModel.facility_id == planta_id)
            rows = session.scalars(stmt).all()
            return [
                DispositivoLayout(
                    id=d.id,
                    planta_id=d.facility_id,
                    device_id=d.device_id,
                    posicion=PosicionLayout(x_porcentaje=float(d.posicion_x), y_porcentaje=float(d.posicion_y)),
                    zona_id=d.zona_id,
                    creado_en=d.created_at,
                    actualizado_en=d.updated_at,
                )
                for d in rows
            ]

    def obtener_instalacion_medidor(self, dispositivo_id: str) -> InstalacionMedidor | None:
        with self._get_session() as session:
            stmt = select(DeviceModel).where(
                (DeviceModel.id == dispositivo_id)
                | (DeviceModel.device_uid == dispositivo_id)
                | (DeviceModel.serial_number == dispositivo_id)
            )
            dev = session.scalars(stmt).first()
            if not dev:
                return None
            return InstalacionMedidor(
                dispositivo_id=dev.id,
                tag_ubicacion=dev.tag_location,
                tipo_instalacion=dev.installation_type,
                fases_con_ti=dev.phases_with_ct,
                ct_fases_invertidas=dev.ct_inverted_phases,
                correccion_angular_fases=dev.ct_phase_angle_offsets,
                invertido=dev.invertido,
                orden_fases=list(dev.orden_fases) if dev.orden_fases else None,
            )

    def dispositivos_con_energia_desde_potencia_corregida(self) -> frozenset[str]:
        ids: set[str] = set()
        with self._get_session() as session:
            stmt = select(DeviceModel.id).where(DeviceModel.energia_desde_potencia_corregida.is_(True))
            ids.update(session.scalars(stmt).all())
        from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

        ids.update(YamlOrganizacionesRepository().dispositivos_con_energia_desde_potencia_corregida())
        return frozenset(ids)

    def obtener_facturas_planta(self, planta_id: str) -> list[FacturaDistribuidora]:
        with self._get_session() as session:
            repo_facturas = MySQLFacturasDistribuidoraRepository(session)
            facturas_sql = repo_facturas.listar_por_planta(planta_id)
            return [
                FacturaDistribuidora(
                    id=str(f.id or f"{f.planta_id}-{f.periodo_facturacion}"),
                    planta_id=f.planta_id,
                    periodo=f.periodo_facturacion,
                    proveedor=f.distribuidora,
                    tipo_dato="potencia",
                    numero_factura=str(f.numero_liquidacion or ""),
                    importe_total_ars=float(f.total_facturado_ars or 0.0),
                )
                for f in facturas_sql
            ]
