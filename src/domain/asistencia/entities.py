"""src/domain/asistencia/entities.py — Diagnóstico y casos de asistencia técnica (#321)."""

from dataclasses import dataclass, field
from datetime import datetime

from src.domain.asistencia.value_objects import EstadoCaso, MotivoAsistencia, NivelHallazgo, ResultadoAviso
from src.domain.telemetria.entities import AlertaDispositivo, Dispositivo, LecturaInstantanea


@dataclass(frozen=True)
class Hallazgo:
    """Un dato real del sistema, con su hora. `codigo` es estable: la app no depende de `texto`."""

    codigo: str
    nivel: NivelHallazgo
    texto: str
    dispositivo_id: str | None = None
    dispositivo_nombre: str | None = None
    medido_en: datetime | None = None


@dataclass(frozen=True)
class Diagnostico:
    hallazgos: tuple[Hallazgo, ...]
    sugerencia: str
    evaluado_en: datetime


@dataclass(frozen=True)
class EvidenciaEquipo:
    """Lo que el sistema tiene guardado de un equipo al momento de evaluar."""

    dispositivo: Dispositivo
    ultima_lectura: LecturaInstantanea | None = None
    alertas_abiertas: tuple[AlertaDispositivo, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class PedidoCaso:
    """Lo que manda el cliente. `clave_envio` identifica un envío del formulario, para no duplicarlo."""

    planta_id: str
    motivo: MotivoAsistencia
    descripcion: str
    usuario_id: str
    clave_envio: str
    dispositivo_id: str | None = None


@dataclass(frozen=True)
class CasoAsistencia:
    id: str
    pedido: PedidoCaso
    dispositivo_nombre: str | None
    diagnostico: Diagnostico
    estado: EstadoCaso
    creado_en: datetime
    actualizado_en: datetime
    aviso: ResultadoAviso = ResultadoAviso.SIN_CONFIGURAR
