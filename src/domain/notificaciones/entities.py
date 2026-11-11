"""src/domain/notificaciones/entities.py."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum


def ahora_utc() -> datetime:
    """Retorna la fecha y hora actual en UTC."""
    return datetime.now(timezone.utc)


class TipoActuador(str, Enum):
    """Tipos de actuadores IoT soportados."""

    SIRENA_BALIZA = "SIRENA_BALIZA"
    DESCONECTOR_CARGA = "DESCONECTOR_CARGA"
    INTERRUPTOR_RELE = "INTERRUPTOR_RELE"
    CONTACTO_SECO = "CONTACTO_SECO"


class EstadoActuador(str, Enum):
    """Estados operativos de un actuador IoT."""

    ON = "ON"
    OFF = "OFF"
    OFFLINE = "OFFLINE"
    ERROR = "ERROR"


class AccionDisparo(str, Enum):
    """Acciones a ejecutar al disparar una alerta."""

    ACTIVAR = "ACTIVAR"
    DESACTIVAR = "DESACTIVAR"
    PULSO = "PULSO"


@dataclass
class ActuadorIoT:
    """Entidad de dominio que representa un actuador IoT."""

    id: str
    planta_id: str
    organizacion_id: str
    nombre: str
    tuya_device_id: str
    local_key: str
    fabricante: str = "GRALF"
    modelo: str = "GF-SMBOX-PLUS"
    ip_lan: str | None = None
    protocol_version: str = "3.4"
    canal_dp: int = 1
    tipo: TipoActuador = TipoActuador.SIRENA_BALIZA
    estado: EstadoActuador = EstadoActuador.OFF
    alerta_asignada: str = "EXCESO_POTENCIA_CONTRATADA"
    accion_al_disparar: AccionDisparo = AccionDisparo.ACTIVAR
    duracion_pulso_segundos: int | None = None
    rearme_automatico: bool = True
    esta_activo: bool = True
    nodo_unifilar_id: str | None = None
    ultimo_comando_en: datetime | None = None
    creado_en: datetime = field(default_factory=ahora_utc)
    actualizado_en: datetime = field(default_factory=ahora_utc)
