"""src/domain/sgc/calibracion_ti.py — Calibración de TI, checklist y trazabilidad SGC-2 (#334)."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone

from src.domain.sgc.exceptions import CalibracionTIInvalidaError, PuestaEnServicioInvalidaError

_FASES_VALIDAS = frozenset({"R", "S", "T"})


@dataclass(frozen=True)
class ParametrosCalibracionTI:
    """Value Object inmutable con parámetros metrológicos y evidencia de placa de los TIs."""

    ct_ratio: float
    operador_responsable: str
    ct_fases_invertidas: tuple[str, ...] = ()
    offsets_angulares_grados: tuple[tuple[str, float], ...] = ()
    orden_fases: str = "RST"
    numeros_serie_sensores: tuple[tuple[str, str], ...] = ()
    fotos_placa_refs: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.ct_ratio <= 0:
            raise CalibracionTIInvalidaError("La relación de transformación (ct_ratio) debe ser mayor a 0.")
        if not self.operador_responsable.strip():
            raise CalibracionTIInvalidaError("El operador responsable de la calibración es obligatorio.")

        orden_norm = self.orden_fases.strip().upper()
        if len(orden_norm) != 3 or set(orden_norm) != _FASES_VALIDAS:
            raise CalibracionTIInvalidaError(
                f"Orden de fases inválido: '{self.orden_fases}'. Debe ser una permutación de R, S, T."
            )

        invertidas_norm = tuple(f.strip().upper() for f in self.ct_fases_invertidas)
        for fase in invertidas_norm:
            if fase not in _FASES_VALIDAS:
                raise CalibracionTIInvalidaError(f"Fase invertida inválida: '{fase}'.")

        offsets_norm: list[tuple[str, float]] = []
        for fase, angulo in self.offsets_angulares_grados:
            f_norm = fase.strip().upper()
            if f_norm not in _FASES_VALIDAS:
                raise CalibracionTIInvalidaError(f"Fase inválida en offset angular: '{fase}'.")
            if not -180.0 <= angulo <= 180.0:
                raise CalibracionTIInvalidaError(f"Offset angular fuera de rango [-180, 180]: {angulo}.")
            offsets_norm.append((f_norm, float(angulo)))

        series_norm: list[tuple[str, str]] = []
        for fase, serie in self.numeros_serie_sensores:
            f_norm = fase.strip().upper()
            if f_norm not in _FASES_VALIDAS:
                raise CalibracionTIInvalidaError(f"Fase inválida en número de serie: '{fase}'.")
            if not serie.strip():
                raise CalibracionTIInvalidaError(
                    f"El número de serie del sensor en fase {f_norm} no puede estar vacío."
                )
            series_norm.append((f_norm, serie.strip()))

        fotos_norm = tuple(ref.strip() for ref in self.fotos_placa_refs if ref.strip())

        object.__setattr__(self, "operador_responsable", self.operador_responsable.strip())
        object.__setattr__(self, "orden_fases", orden_norm)
        object.__setattr__(self, "ct_fases_invertidas", invertidas_norm)
        object.__setattr__(self, "offsets_angulares_grados", tuple(offsets_norm))
        object.__setattr__(self, "numeros_serie_sensores", tuple(series_norm))
        object.__setattr__(self, "fotos_placa_refs", fotos_norm)

    def a_dict_trazabilidad(self) -> dict[str, object]:
        """Serialización determinística compatible con auditoria_cambios_ti."""
        return {
            "ct_ratio": self.ct_ratio,
            "ct_fases_invertidas": list(self.ct_fases_invertidas),
            "offsets_angulares_grados": {f: a for f, a in self.offsets_angulares_grados},
            "orden_fases": self.orden_fases,
            "numeros_serie_sensores": {f: s for f, s in self.numeros_serie_sensores},
            "fotos_placa_refs": list(self.fotos_placa_refs),
            "operador_responsable": self.operador_responsable,
        }


@dataclass(frozen=True)
class ItemChecklistSgc:
    """Ítem individual de la lista de verificación ISO 9001 §7.1.5."""

    codigo: str
    descripcion: str
    obligatorio: bool = True
    verificado: bool = False
    observacion: str | None = None

    def __post_init__(self) -> None:
        if not self.codigo.strip() or not self.descripcion.strip():
            raise PuestaEnServicioInvalidaError("Código y descripción del ítem de checklist son obligatorios.")


@dataclass(frozen=True)
class ChecklistVerificacionSgc:
    """Checklist inmutable de verificación física y metrológica de TI."""

    items: tuple[ItemChecklistSgc, ...]

    @classmethod
    def checklist_base_ti(cls) -> ChecklistVerificacionSgc:
        return cls(
            items=(
                ItemChecklistSgc("TI-RATIO", "Verificar relación de transformación (ct_ratio) contra placa"),
                ItemChecklistSgc("TI-POLARIDAD", "Verificar polaridad K->L de cada TI (sin fases invertidas)"),
                ItemChecklistSgc("TI-ORDEN-FASES", "Verificar secuencia y orden de fases RST"),
                ItemChecklistSgc("TI-SERIES-FOTO", "Registrar número de serie de sensores y foto de placa"),
            )
        )

    @property
    def items_obligatorios_pendientes(self) -> tuple[ItemChecklistSgc, ...]:
        return tuple(item for item in self.items if item.obligatorio and not item.verificado)

    @property
    def esta_completo_obligatorios(self) -> bool:
        return len(self.items_obligatorios_pendientes) == 0

    def marcar_item(
        self, codigo: str, verificado: bool = True, observacion: str | None = None
    ) -> ChecklistVerificacionSgc:
        encontrado = False
        nuevos: list[ItemChecklistSgc] = []
        for item in self.items:
            if item.codigo == codigo:
                encontrado = True
                nuevos.append(replace(item, verificado=verificado, observacion=observacion))
            else:
                nuevos.append(item)
        if not encontrado:
            raise PuestaEnServicioInvalidaError(f"Ítem de checklist no encontrado: '{codigo}'.")
        return ChecklistVerificacionSgc(items=tuple(nuevos))


@dataclass(frozen=True)
class RegistroCambioCalibracionTI:
    """Evento de trazabilidad compatible con el contrato RepositorioAuditoriaCambiosTIPort."""

    device_id: str
    tipo_cambio: str
    valor_anterior: dict[str, object] | None
    valor_nuevo: dict[str, object]
    motivo: str
    usuario: str
    timestamp: datetime


class TrazabilidadCalibracionTIService:
    """Genera registros auditables de cambios de calibración TI para auditoria_cambios_ti."""

    @staticmethod
    def generar_registro_auditoria(
        device_id: str,
        calibracion_nueva: ParametrosCalibracionTI,
        usuario: str,
        motivo: str,
        calibracion_anterior: ParametrosCalibracionTI | None = None,
        timestamp: datetime | None = None,
    ) -> RegistroCambioCalibracionTI:
        if not device_id.strip() or not usuario.strip() or not motivo.strip():
            raise CalibracionTIInvalidaError("device_id, usuario y motivo son obligatorios para trazabilidad TI.")
        return RegistroCambioCalibracionTI(
            device_id=device_id.strip(),
            tipo_cambio="CALIBRACION_TI_SGC",
            valor_anterior=calibracion_anterior.a_dict_trazabilidad() if calibracion_anterior else None,
            valor_nuevo=calibracion_nueva.a_dict_trazabilidad(),
            motivo=motivo.strip(),
            usuario=usuario.strip(),
            timestamp=timestamp or datetime.now(timezone.utc),
        )
