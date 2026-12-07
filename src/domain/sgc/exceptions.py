"""src/domain/sgc/exceptions.py — Excepciones de dominio para SGC ISO 9001:2015 (#333)."""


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
