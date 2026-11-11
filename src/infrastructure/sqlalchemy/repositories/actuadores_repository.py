"""src/infrastructure/sqlalchemy/repositories/actuadores_repository.py."""

from sqlalchemy.orm import Session

from src.domain.notificaciones.entities import (
    AccionDisparo,
    ActuadorIoT,
    EstadoActuador,
    TipoActuador,
)
from src.domain.notificaciones.ports import RepositorioActuadoresPort
from src.infrastructure.sqlalchemy.models import IoTActuatorModel


class SQLAlchemyActuadoresRepository(RepositorioActuadoresPort):
    """Implementación SQLAlchemy para el repositorio de actuadores IoT."""

    def __init__(self, db: Session) -> None:
        self._db = db

    def _to_entity(self, model: IoTActuatorModel) -> ActuadorIoT:
        return ActuadorIoT(
            id=model.id,
            planta_id=model.facility_id,
            organizacion_id=model.organization_id,
            nombre=model.name,
            fabricante=model.manufacturer,
            modelo=model.model,
            tuya_device_id=model.tuya_device_id,
            local_key=model.local_key,
            ip_lan=model.ip_lan,
            protocol_version=model.protocol_version,
            canal_dp=model.dp_channel,
            tipo=TipoActuador(model.actuator_type)
            if model.actuator_type in TipoActuador._value2member_map_
            else TipoActuador.SIRENA_BALIZA,
            estado=EstadoActuador(model.status)
            if model.status in EstadoActuador._value2member_map_
            else EstadoActuador.OFF,
            alerta_asignada=model.alert_type,
            accion_al_disparar=AccionDisparo(model.trigger_action)
            if model.trigger_action in AccionDisparo._value2member_map_
            else AccionDisparo.ACTIVAR,
            duracion_pulso_segundos=model.pulse_duration_seconds,
            rearme_automatico=model.auto_reset,
            esta_activo=model.is_active,
            nodo_unifilar_id=model.unifilar_node_id,
            ultimo_comando_en=model.last_command_at,
            creado_en=model.created_at,
            actualizado_en=model.updated_at,
        )

    def obtener_por_id(self, actuador_id: str) -> ActuadorIoT | None:
        model = self._db.query(IoTActuatorModel).filter(IoTActuatorModel.id == actuador_id).first()
        return self._to_entity(model) if model else None

    def listar_por_planta(self, planta_id: str, solo_activos: bool = True) -> list[ActuadorIoT]:
        query = self._db.query(IoTActuatorModel).filter(IoTActuatorModel.facility_id == planta_id)
        if solo_activos:
            query = query.filter(IoTActuatorModel.is_active.is_(True))
        return [self._to_entity(m) for m in query.all()]

    def listar_por_alerta(self, planta_id: str, tipo_alerta: str) -> list[ActuadorIoT]:
        query = self._db.query(IoTActuatorModel).filter(
            IoTActuatorModel.facility_id == planta_id,
            IoTActuatorModel.alert_type == tipo_alerta,
            IoTActuatorModel.is_active.is_(True),
        )
        return [self._to_entity(m) for m in query.all()]

    def listar_por_organizacion(self, organizacion_id: str) -> list[ActuadorIoT]:
        query = self._db.query(IoTActuatorModel).filter(IoTActuatorModel.organization_id == organizacion_id)
        return [self._to_entity(m) for m in query.all()]

    def guardar(self, actuador: ActuadorIoT) -> ActuadorIoT:
        model = self._db.query(IoTActuatorModel).filter(IoTActuatorModel.id == actuador.id).first()
        if not model:
            model = IoTActuatorModel(
                id=actuador.id,
                facility_id=actuador.planta_id,
                organization_id=actuador.organizacion_id,
                name=actuador.nombre,
                manufacturer=actuador.fabricante,
                model=actuador.modelo,
                tuya_device_id=actuador.tuya_device_id,
                local_key=actuador.local_key,
                ip_lan=actuador.ip_lan,
                protocol_version=actuador.protocol_version,
                dp_channel=actuador.canal_dp,
                actuator_type=actuador.tipo.value if isinstance(actuador.tipo, TipoActuador) else str(actuador.tipo),
                status=actuador.estado.value if isinstance(actuador.estado, EstadoActuador) else str(actuador.estado),
                alert_type=actuador.alerta_asignada,
                trigger_action=actuador.accion_al_disparar.value
                if isinstance(actuador.accion_al_disparar, AccionDisparo)
                else str(actuador.accion_al_disparar),
                pulse_duration_seconds=actuador.duracion_pulso_segundos,
                auto_reset=actuador.rearme_automatico,
                is_active=actuador.esta_activo,
                unifilar_node_id=actuador.nodo_unifilar_id,
                last_command_at=actuador.ultimo_comando_en,
            )
            self._db.add(model)
        else:
            model.facility_id = actuador.planta_id
            model.organization_id = actuador.organizacion_id
            model.name = actuador.nombre
            model.manufacturer = actuador.fabricante
            model.model = actuador.modelo
            model.tuya_device_id = actuador.tuya_device_id
            model.local_key = actuador.local_key
            model.ip_lan = actuador.ip_lan
            model.protocol_version = actuador.protocol_version
            model.dp_channel = actuador.canal_dp
            model.actuator_type = actuador.tipo.value if isinstance(actuador.tipo, TipoActuador) else str(actuador.tipo)
            model.status = (
                actuador.estado.value if isinstance(actuador.estado, EstadoActuador) else str(actuador.estado)
            )
            model.alert_type = actuador.alerta_asignada
            model.trigger_action = (
                actuador.accion_al_disparar.value
                if isinstance(actuador.accion_al_disparar, AccionDisparo)
                else str(actuador.accion_al_disparar)
            )
            model.pulse_duration_seconds = actuador.duracion_pulso_segundos
            model.auto_reset = actuador.rearme_automatico
            model.is_active = actuador.esta_activo
            model.unifilar_node_id = actuador.nodo_unifilar_id
            model.last_command_at = actuador.ultimo_comando_en

        self._db.commit()
        self._db.refresh(model)
        return self._to_entity(model)

    def eliminar(self, actuador_id: str) -> bool:
        model = self._db.query(IoTActuatorModel).filter(IoTActuatorModel.id == actuador_id).first()
        if not model:
            return False
        self._db.delete(model)
        self._db.commit()
        return True
