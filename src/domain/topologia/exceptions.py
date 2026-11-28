"""src/domain/topologia/exceptions.py — Excepciones de negocio del dominio de topología."""


class TopologiaError(Exception):
    """Excepción base del dominio de topología y datos maestros."""


class CuitInvalidoError(TopologiaError):
    """Se lanza cuando un CUIT no cumple el algoritmo Módulo 11 o formato requerido."""


class EmailInvalidoError(TopologiaError):
    """Se lanza cuando un correo de contacto no cumple con el formato estándar."""


class CoordenadasInvalidasError(TopologiaError):
    """Se lanza cuando las coordenadas espaciales o dimensiones escapan al rango válido (0 a 100%)."""


class TensionNominalInvalidaError(TopologiaError):
    """Se lanza cuando el valor de tensión nominal es menor o igual a cero o no físico."""


class JerarquiaCiclicaError(TopologiaError):
    """Se lanza cuando un activo unifilar intenta asignarse como su propio ancestro (ciclo en DAG)."""


class ZonaNoEncontradaError(TopologiaError):
    """Se lanza cuando se intenta acceder o mutar una zona inexistente dentro de una planta."""


class DispositivoLayoutNoEncontradoError(TopologiaError):
    """Se lanza cuando se intenta acceder o mutar un layout de dispositivo inexistente en la planta."""


class InvariantePlantaError(TopologiaError):
    """Se lanza cuando se violan las reglas de consistencia interna del agregado Planta."""


class OrganizacionNoEncontradaError(TopologiaError):
    """Se lanza cuando se busca una organización inexistente."""


class OrganizacionDuplicadaError(TopologiaError):
    """Se lanza cuando ya existe una organización con el mismo ID o CUIT."""


class PlantaNoEncontradaError(TopologiaError):
    """Se lanza cuando se busca una planta inexistente."""


class PlantaDuplicadaError(TopologiaError):
    """Se lanza cuando ya existe una planta con el mismo ID o slug."""


class ActivoUnifilarNoEncontradoError(TopologiaError):
    """Se lanza cuando se busca un activo unifilar inexistente."""
