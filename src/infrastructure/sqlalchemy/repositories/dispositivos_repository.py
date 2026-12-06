"""src/infrastructure/sqlalchemy/repositories/dispositivos_repository.py."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from src.domain.telemetria.entities import Dispositivo, estado_segun_vigencia
from src.domain.telemetria.ports import RepositorioDispositivosPort
from src.domain.telemetria.value_objects import EstadoDispositivo, MacAddress
from src.infrastructure.sqlalchemy.models import DeviceModel, FacilityModel


def _max_datetime(dt1: datetime | None, dt2: datetime | None) -> datetime | None:
    if dt1 is None:
        return dt2
    if dt2 is None:
        return dt1
    t1 = dt1 if dt1.tzinfo else dt1.replace(tzinfo=timezone.utc)
    t2 = dt2 if dt2.tzinfo else dt2.replace(tzinfo=timezone.utc)
    return dt1 if t1 >= t2 else dt2


class MySQLDispositivosRepository(RepositorioDispositivosPort):
    def __init__(self, db: Session):
        self.db = db

    def _to_entity(self, model: DeviceModel) -> Dispositivo:
        tension_raw = getattr(model, "tension_nominal_v", None)
        tension_nominal_v = float(tension_raw) if tension_raw is not None else None
        return Dispositivo(
            id=model.id,
            device_uid=MacAddress(model.device_uid),
            medidor_id=int(model.medidor_id) if getattr(model, "medidor_id", None) is not None else 0,
            nombre=model.name,
            modelo=model.model,
            planta_id=model.facility_id,
            numero_serie=model.serial_number,
            version_hw=model.hw_version,
            version_fw=model.fw_version,
            ubicacion_tag=model.tag_location,
            esta_activo=model.esta_activo,
            estado=EstadoDispositivo(model.estado)
            if model.estado in EstadoDispositivo._value2member_map_
            else EstadoDispositivo.OFFLINE,
            visto_por_ultima_vez=model.last_seen_at,
            tipo_instalacion=getattr(model, "installation_type", "CONSUMO") or "CONSUMO",
            fases_con_ti=getattr(model, "phases_with_ct", "R,S,T") or "R,S,T",
            ct_fases_invertidas=getattr(model, "ct_inverted_phases", "") or "",
            correccion_angular_fases=getattr(model, "ct_phase_angle_offsets", "") or "",
            categoria_tarifaria=getattr(model, "categoria_tarifaria", "T2") or "T2",
            penalizacion_reactiva_aplica=getattr(model, "penalizacion_reactiva_aplica", True),
            tension_nominal_v=tension_nominal_v,
            creado_en=model.created_at,
            actualizado_en=model.updated_at,
        )

    def obtener_por_id(self, dispositivo_id: str) -> Dispositivo | None:
        model = self.db.query(DeviceModel).filter(DeviceModel.id == dispositivo_id).first()
        return self._to_entity(model) if model else None

    def obtener_por_uid(self, uid: MacAddress, medidor_id: int = 0) -> Dispositivo | None:
        # (device_uid, medidor_id) es único por restricción: no hace falta .first() ni elegir una fila.
        model = (
            self.db.query(DeviceModel)
            .filter(DeviceModel.device_uid == uid.valor, DeviceModel.medidor_id == medidor_id)
            .one_or_none()
        )
        return self._to_entity(model) if model else None

    def listar(self, planta_id: str | None = None, organizacion_id: str | None = None) -> list[Dispositivo]:
        query = self.db.query(DeviceModel)
        if organizacion_id:
            query = query.join(FacilityModel, DeviceModel.facility_id == FacilityModel.id).filter(
                FacilityModel.organization_id == organizacion_id
            )
        if planta_id:
            query = query.filter(DeviceModel.facility_id == planta_id)
        return [self._to_entity(m) for m in query.all()]

    def contar_por_organizacion(self, organizacion_id: str) -> int:
        return (
            self.db.query(DeviceModel)
            .join(FacilityModel, DeviceModel.facility_id == FacilityModel.id)
            .filter(FacilityModel.organization_id == organizacion_id)
            .count()
        )

    def guardar(self, dispositivo: Dispositivo) -> Dispositivo:
        estado = estado_segun_vigencia(dispositivo.esta_activo, dispositivo.estado)
        model = self.db.query(DeviceModel).filter(DeviceModel.id == dispositivo.id).first()
        if not model:
            model = DeviceModel(
                id=dispositivo.id,
                facility_id=dispositivo.planta_id,
                device_uid=dispositivo.device_uid.valor,
                medidor_id=dispositivo.medidor_id,
                serial_number=dispositivo.numero_serie,
                name=dispositivo.nombre,
                model=dispositivo.modelo,
                hw_version=dispositivo.version_hw,
                fw_version=dispositivo.version_fw,
                tag_location=dispositivo.ubicacion_tag,
                esta_activo=dispositivo.esta_activo,
                estado=estado.value,
                last_seen_at=dispositivo.visto_por_ultima_vez,
                installation_type=dispositivo.tipo_instalacion,
                phases_with_ct=dispositivo.fases_con_ti,
                ct_inverted_phases=dispositivo.ct_fases_invertidas,
                ct_phase_angle_offsets=dispositivo.correccion_angular_fases,
                categoria_tarifaria=dispositivo.categoria_tarifaria or "T2",
                penalizacion_reactiva_aplica=dispositivo.penalizacion_reactiva_aplica,
                tension_nominal_v=dispositivo.tension_nominal_v,
            )
            self.db.add(model)
        else:
            model.name = dispositivo.nombre
            model.facility_id = dispositivo.planta_id
            model.model = dispositivo.modelo
            model.serial_number = dispositivo.numero_serie
            model.hw_version = dispositivo.version_hw
            model.fw_version = dispositivo.version_fw
            model.tag_location = dispositivo.ubicacion_tag
            model.esta_activo = dispositivo.esta_activo
            model.estado = estado.value
            model.last_seen_at = _max_datetime(model.last_seen_at, dispositivo.visto_por_ultima_vez)
            model.installation_type = dispositivo.tipo_instalacion
            model.phases_with_ct = dispositivo.fases_con_ti
            model.ct_inverted_phases = dispositivo.ct_fases_invertidas
            model.ct_phase_angle_offsets = dispositivo.correccion_angular_fases
            model.categoria_tarifaria = dispositivo.categoria_tarifaria or "T2"
            model.penalizacion_reactiva_aplica = dispositivo.penalizacion_reactiva_aplica
            model.tension_nominal_v = dispositivo.tension_nominal_v

        self.db.commit()
        self.db.refresh(model)
        return self._to_entity(model)

    def actualizar_heartbeat(
        self,
        dispositivo_id: str,
        estado: EstadoDispositivo,
        visto_por_ultima_vez: datetime | None,
        numero_serie: str | None = None,
        version_fw: str | None = None,
        version_hw: str | None = None,
    ) -> None:
        model = self.db.query(DeviceModel).filter(DeviceModel.id == dispositivo_id).first()
        if not model:
            return
        # Manda la fila, no quien llama: la ingesta puede tener en memoria un equipo ya desactivado (#552).
        model.estado = estado_segun_vigencia(model.esta_activo, estado).value
        model.last_seen_at = _max_datetime(model.last_seen_at, visto_por_ultima_vez)
        if numero_serie:
            model.serial_number = numero_serie
        if version_fw:
            model.fw_version = version_fw
        if version_hw:
            model.hw_version = version_hw
        self.db.commit()
