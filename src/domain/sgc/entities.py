"""src/domain/sgc/entities.py — Agregado PuestaEnServicio y máquina de estados (#333)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone

from src.domain.sgc.calibracion_ti import (
    ChecklistVerificacionSgc,
    ParametrosCalibracionTI,
    RegistroCambioCalibracionTI,
    TrazabilidadCalibracionTIService,
)
from src.domain.sgc.exceptions import (
    HomologacionBloqueadaError,
    PuestaEnServicioInvalidaError,
    TransicionSgcInvalidaError,
)
from src.domain.sgc.value_objects import (
    EstadoPuestaEnServicio,
    NoConformidadMetrologica,
    OrdenTrabajoSgc,
)

TRANSICIONES_PERMITIDAS: dict[EstadoPuestaEnServicio, frozenset[EstadoPuestaEnServicio]] = {
    EstadoPuestaEnServicio.PLANIFICADA: frozenset(
        {
            EstadoPuestaEnServicio.RELEVAMIENTO_IN_SITU,
            EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME,
        }
    ),
    EstadoPuestaEnServicio.RELEVAMIENTO_IN_SITU: frozenset(
        {
            EstadoPuestaEnServicio.CONEXIONADO_FISICO,
            EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME,
        }
    ),
    EstadoPuestaEnServicio.CONEXIONADO_FISICO: frozenset(
        {
            EstadoPuestaEnServicio.VALIDACION_METROLOGICA,
            EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME,
        }
    ),
    EstadoPuestaEnServicio.VALIDACION_METROLOGICA: frozenset(
        {
            EstadoPuestaEnServicio.HOMOLOGADA,
            EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME,
            EstadoPuestaEnServicio.CONEXIONADO_FISICO,
        }
    ),
    EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME: frozenset(
        {
            EstadoPuestaEnServicio.CONEXIONADO_FISICO,
        }
    ),
    EstadoPuestaEnServicio.HOMOLOGADA: frozenset(),
}


@dataclass(frozen=True)
class TransicionEstadoSgc:
    """Registro inmutable de una transición de estado de puesta en servicio."""

    estado_origen: EstadoPuestaEnServicio
    estado_destino: EstadoPuestaEnServicio
    registrado_en: datetime
    actor: str
    motivo: str | None = None


@dataclass(frozen=True)
class OrdenCambioSgc:
    """Orden de cambio formal para modificar una calibración TI ya homologada."""

    id: str
    planta_id: str
    dispositivo_id: str
    motivo: str
    autorizado_por: str
    creada_en: datetime


@dataclass(frozen=True)
class PuestaEnServicio:
    """Agregado raíz para el flujo ISO 9001 de puesta en servicio de un medidor."""

    puesta_id: str
    orden_trabajo: OrdenTrabajoSgc
    estado: EstadoPuestaEnServicio = EstadoPuestaEnServicio.PLANIFICADA
    no_conformidades: tuple[NoConformidadMetrologica, ...] = ()
    historial: tuple[TransicionEstadoSgc, ...] = ()
    calibracion_ti: ParametrosCalibracionTI | None = None
    calibraciones_anteriores: tuple[ParametrosCalibracionTI, ...] = ()
    checklist: ChecklistVerificacionSgc | None = None
    creada_en: datetime = datetime(2026, 1, 1, tzinfo=timezone.utc)
    actualizada_en: datetime = datetime(2026, 1, 1, tzinfo=timezone.utc)

    def __post_init__(self) -> None:
        if not self.puesta_id.strip():
            raise PuestaEnServicioInvalidaError("El identificador puesta_id no puede estar vacío.")
        if self.estado == EstadoPuestaEnServicio.HOMOLOGADA and self.tiene_no_conformidades_abiertas:
            raise HomologacionBloqueadaError(
                "No puede existir una puesta en servicio HOMOLOGADA con no conformidades abiertas."
            )

    @property
    def no_conformidades_abiertas(self) -> tuple[NoConformidadMetrologica, ...]:
        return tuple(nc for nc in self.no_conformidades if not nc.resuelta)

    @property
    def tiene_no_conformidades_abiertas(self) -> bool:
        return any(not nc.resuelta for nc in self.no_conformidades)

    def avanzar_a(
        self,
        estado_destino: EstadoPuestaEnServicio,
        actor: str,
        en: datetime | None = None,
        motivo: str | None = None,
    ) -> PuestaEnServicio:
        """Ejecuta una transición validada por la máquina de estados e invariantes."""
        if not actor.strip():
            raise PuestaEnServicioInvalidaError("El actor de la transición es obligatorio.")
        permitidos = TRANSICIONES_PERMITIDAS[self.estado]
        if estado_destino not in permitidos:
            raise TransicionSgcInvalidaError(f"Transición ilegal de '{self.estado.value}' a '{estado_destino.value}'.")
        if estado_destino == EstadoPuestaEnServicio.HOMOLOGADA and self.tiene_no_conformidades_abiertas:
            abiertas = ", ".join(nc.codigo for nc in self.no_conformidades_abiertas)
            raise HomologacionBloqueadaError(f"Homologación bloqueada: existen no conformidades abiertas ({abiertas}).")
        if (
            estado_destino == EstadoPuestaEnServicio.HOMOLOGADA
            and self.checklist is not None
            and not self.checklist.esta_completo_obligatorios
        ):
            pendientes = ", ".join(item.codigo for item in self.checklist.items_obligatorios_pendientes)
            raise HomologacionBloqueadaError(
                f"Homologación bloqueada: ítems obligatorios del checklist sin verificar ({pendientes})."
            )

        marca = en or datetime.now(timezone.utc)
        evento = TransicionEstadoSgc(
            estado_origen=self.estado,
            estado_destino=estado_destino,
            registrado_en=marca,
            actor=actor.strip(),
            motivo=motivo,
        )
        return replace(
            self,
            estado=estado_destino,
            historial=(*self.historial, evento),
            actualizada_en=marca,
        )

    def registrar_no_conformidad(self, nc: NoConformidadMetrologica) -> PuestaEnServicio:
        """Agrega una no conformidad (prohibido si ya está homologada)."""
        if self.estado == EstadoPuestaEnServicio.HOMOLOGADA:
            raise TransicionSgcInvalidaError(
                "No se pueden registrar no conformidades sobre una puesta en servicio ya HOMOLOGADA."
            )
        return replace(self, no_conformidades=(*self.no_conformidades, nc))

    def resolver_no_conformidad(self, codigo: str, observacion: str) -> PuestaEnServicio:
        """Marca como resuelta una no conformidad abierta identificada por su código."""
        if not observacion.strip():
            raise PuestaEnServicioInvalidaError("La observación de resolución es obligatoria.")
        encontrada = False
        actualizadas: list[NoConformidadMetrologica] = []
        for nc in self.no_conformidades:
            if nc.codigo == codigo and not nc.resuelta and not encontrada:
                encontrada = True
                actualizadas.append(replace(nc, resuelta=True, observacion_resolucion=observacion.strip()))
            else:
                actualizadas.append(nc)
        if not encontrada:
            raise PuestaEnServicioInvalidaError(f"No se encontró una no conformidad abierta con código '{codigo}'.")
        return replace(self, no_conformidades=tuple(actualizadas))

    def actualizar_checklist(self, checklist: ChecklistVerificacionSgc) -> PuestaEnServicio:
        """Asocia o actualiza el checklist de verificación física/TI."""
        if self.estado == EstadoPuestaEnServicio.HOMOLOGADA:
            raise TransicionSgcInvalidaError("No se puede modificar el checklist de una puesta en servicio HOMOLOGADA.")
        return replace(self, checklist=checklist)

    def registrar_calibracion_ti(
        self,
        calibracion: ParametrosCalibracionTI,
        actor: str,
        motivo: str = "Calibración TI en puesta en servicio",
        orden_cambio_id: str | None = None,
        en: datetime | None = None,
    ) -> tuple[PuestaEnServicio, RegistroCambioCalibracionTI]:
        """Registra calibración TI y genera registro de trazabilidad para auditoria_cambios_ti."""
        if self.estado == EstadoPuestaEnServicio.HOMOLOGADA and not (orden_cambio_id and orden_cambio_id.strip()):
            raise TransicionSgcInvalidaError(
                "No se puede alterar una calibración HOMOLOGADA sin una orden de cambio documentada."
            )
        marca = en or datetime.now(timezone.utc)
        motivo_efectivo = f"[{orden_cambio_id.strip()}] {motivo}" if orden_cambio_id else motivo
        registro = TrazabilidadCalibracionTIService.generar_registro_auditoria(
            device_id=self.orden_trabajo.dispositivo_id,
            calibracion_nueva=calibracion,
            usuario=actor,
            motivo=motivo_efectivo,
            calibracion_anterior=self.calibracion_ti,
            timestamp=marca,
        )
        anteriores = (
            (*self.calibraciones_anteriores, self.calibracion_ti)
            if self.calibracion_ti is not None
            else self.calibraciones_anteriores
        )
        return replace(
            self,
            calibracion_ti=calibracion,
            calibraciones_anteriores=anteriores,
            actualizada_en=marca,
        ), registro
