"""src/domain/sgc/exceptions.py — Excepciones de dominio para SGC ISO 9001:2015 (#333)."""

from __future__ import annotations

from collections.abc import Sequence

from src.domain.sgc.validacion_registros import ProblemaRegistro


class DominioSgcException(Exception):
    """Excepción base del dominio SGC (Sistema de Gestión de la Calidad)."""


class PuestaEnServicioInvalidaError(DominioSgcException):
    """Lanzada cuando los datos iniciales de una puesta en servicio son inválidos."""


class TransicionSgcInvalidaError(DominioSgcException):
    """Lanzada ante una transición de estado no permitida en PuestaEnServicio."""


class HomologacionBloqueadaError(DominioSgcException):
    """Lanzada al intentar homologar con no conformidades abiertas o requisitos pendientes."""


class CalibracionTIInvalidaError(DominioSgcException):
    """Lanzada cuando los parámetros de calibración de TI incumplen invariantes metrológicas."""


class _ProblemasRegistroError(DominioSgcException):
    """Base de los errores de registro que informan todos los problemas juntos."""

    def __init__(self, mensaje: str, problemas: Sequence[ProblemaRegistro]) -> None:
        super().__init__(mensaje)
        self.problemas = tuple(problemas)


class DatosRegistroInvalidosError(_ProblemasRegistroError):
    """Lanzada cuando los datos no respetan los campos o los tipos de la plantilla."""

    def __init__(self, problemas: Sequence[ProblemaRegistro]) -> None:
        super().__init__("Los datos no respetan la plantilla.", problemas)


class RegistroIncompletoError(_ProblemasRegistroError):
    """Lanzada al liberar un registro al que le faltan datos o controles."""

    def __init__(self, problemas: Sequence[ProblemaRegistro]) -> None:
        super().__init__("El registro no cumple lo que exige la plantilla para liberar.", problemas)


class RegistroNoEncontradoError(DominioSgcException):
    """Lanzada cuando no existe un registro con ese identificador."""


class RegistroCerradoError(DominioSgcException):
    """Lanzada al intentar modificar un registro LIBERADO o NO_LIBERADO."""

    def __init__(self, registro_id: str) -> None:
        super().__init__(f"El registro {registro_id} está cerrado: se corrige con un reemplazo.")


class RegistroNoReemplazableError(DominioSgcException):
    """Lanzada al reemplazar un borrador o un registro que ya tiene reemplazo."""
