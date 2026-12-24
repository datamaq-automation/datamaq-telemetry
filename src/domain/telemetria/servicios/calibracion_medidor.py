"""src/domain/telemetria/servicios/calibracion_medidor.py — Quién cambia la calibración de un medidor, y por dónde (#328)."""

from abc import ABC, abstractmethod
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace

from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.exceptions import (
    CalibracionFueraDeRutaError,
    CalibracionNoPermitidaError,
    TipoInstalacionInvalidoError,
)

# No se guardan al editar el equipo: los escribe y audita la ruta de calibración, que pide un motivo.
CAMPOS_DE_LA_RUTA_DE_CALIBRACION = frozenset({"invertido", "orden_fases", "ct_ratio"})
CAMPOS_CALIBRACION = CAMPOS_DE_LA_RUTA_DE_CALIBRACION | {
    "tipo_instalacion",
    "fases_con_ti",
    "ct_fases_invertidas",
    "correccion_angular_fases",
}
# Los únicos que lee el código. Con otro, el equipo deja de evaluar el TI invertido sin que nadie se entere.
TIPOS_INSTALACION = frozenset({"CONSUMO", "GENERACION_FV", "1P2W"})
_TODAS_LAS_FASES = ("R", "S", "T")


@dataclass(frozen=True)
class CalibracionGuardada:
    """Lo que guardó la ruta de calibración, para mostrarlo y compararlo.

    No se carga en el repositorio de equipos a propósito: la ingesta usa ese `Dispositivo`, y la energía de un equipo ya
    calibrado empezaría a corregirse de otra manera. La medición la lee por `configuracion_dispositivo_loader`.
    """

    invertido: bool = False
    orden_fases: tuple[str, ...] | None = None

    @classmethod
    def desde_base(cls, invertido: bool | None, orden_fases: str | None) -> "CalibracionGuardada":
        """La base guarda el orden como texto: `R-T-S`."""
        return cls(bool(invertido), _lista((orden_fases or "").replace("-", ",")) or None)

    def aplicar(self, dispositivo: Dispositivo) -> Dispositivo:
        """Copia para mostrar. Misma precedencia que la medición: lo guardado, y si no hay nada, lo del YAML."""
        return replace(
            dispositivo,
            invertido=self.invertido or dispositivo.invertido,
            orden_fases=list(self.orden_fases) if self.orden_fases else dispositivo.orden_fases,
        )


class LectorCalibracionPort(ABC):
    @abstractmethod
    def leer(self, dispositivos: Collection[str]) -> dict[str, CalibracionGuardada]:
        """Por id de equipo."""


def normalizar_tipo_instalacion(valor: str) -> str:
    tipo = valor.strip().upper()
    if tipo not in TIPOS_INSTALACION:
        raise TipoInstalacionInvalidoError(
            f"Tipo de instalación no válido: '{valor}'. Valores aceptados: {', '.join(sorted(TIPOS_INSTALACION))}."
        )
    return tipo


def _lista(valor: object) -> tuple[str, ...]:
    partes = valor.split(",") if isinstance(valor, str) else valor if isinstance(valor, (list, tuple)) else ()
    return tuple(fase for parte in partes if (fase := str(parte).strip().upper()))


def _normalizar(campo: str, valor: object) -> object:
    """Dos valores que significan lo mismo dan igual: nulo, vacío, espacios, mayúsculas y orden de las fases."""
    if campo == "orden_fases":  # acá el orden es el dato
        return _lista(valor) or _TODAS_LAS_FASES
    if campo == "fases_con_ti":
        return frozenset(_lista(valor) or _TODAS_LAS_FASES)
    if campo in ("ct_fases_invertidas", "correccion_angular_fases"):
        return frozenset(parte.replace(" ", "") for parte in _lista(valor))
    if campo == "invertido":
        return bool(valor)
    if campo == "tipo_instalacion":
        return str(valor or "CONSUMO").strip().upper()
    return (valor.strip() or None) if isinstance(valor, str) else valor


def campos_que_cambian(dispositivo: Dispositivo, valores: Mapping[str, object]) -> set[str]:
    """`None` es «no tocar». La app manda siempre varios campos, aunque se edite uno solo."""
    return {
        campo
        for campo, valor in valores.items()
        if valor is not None and _normalizar(campo, valor) != _normalizar(campo, getattr(dispositivo, campo, None))
    }


def exigir_permiso_de_calibracion(cambian: Collection[str], puede_calibrar: bool) -> None:
    calibracion = sorted(CAMPOS_CALIBRACION.intersection(cambian))
    if calibracion and not puede_calibrar:
        raise CalibracionNoPermitidaError(f"La calibración del medidor la cambia DataMaq: {', '.join(calibracion)}.")
    fuera_de_ruta = sorted(CAMPOS_DE_LA_RUTA_DE_CALIBRACION.intersection(cambian))
    if fuera_de_ruta:
        raise CalibracionFueraDeRutaError(
            f"{', '.join(fuera_de_ruta)}: se cambia con PATCH /api/v1/dispositivos/{{id}}/calibracion, que pide un motivo."
        )
