"""src/domain/sge/exceptions.py."""


class DominioSgeException(Exception):
    """Excepción base del dominio SGE ISO 50001."""

    def __init__(self, mensaje: str) -> None:
        self.mensaje = mensaje
        super().__init__(mensaje)


class ArticuloSgeNoEncontradoError(DominioSgeException):
    """El artículo de documentación SGE solicitado no existe."""


class RolNoAutorizadoParaPrevisualizacionError(DominioSgeException):
    """El rol del usuario no tiene privilegios para previsualizar documentación de otros roles."""


class CapacitacionNoAutorizadaParaRolError(DominioSgeException):
    """El artículo de capacitación no corresponde al rol del usuario."""


class CapacitacionYaRegistradaError(DominioSgeException):
    """El usuario ya tiene registrado un acuse para esta capacitación."""


class PlanAccionNoEncontradoError(DominioSgeException):
    """El plan de acción energético solicitado no existe."""


class HitoPlanAccionNoEncontradoError(DominioSgeException):
    """El hito del plan de acción energético solicitado no existe."""


class TransicionPdcaInvalidaError(DominioSgeException):
    """La transición de estado solicitada no respeta el ciclo PDCA."""


class PlanAccionInvalidoError(DominioSgeException):
    """Los datos del plan de acción energético son inválidos."""


class LineaBaseEnergeticaInvalidaError(DominioSgeException):
    """La línea de base no cumple los requisitos mínimos (fuente, período o valores)."""


class LineaBaseEnergeticaEnConflictoError(DominioSgeException):
    """El nodo ya tiene una línea de base vigente, o la que se quiere reemplazar no lo es."""
