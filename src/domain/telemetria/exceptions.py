"""src/domain/telemetria/exceptions.py."""

from decimal import Decimal


class DominioTelemetriaException(Exception):
    """Excepción base del dominio de telemetría."""

    def __init__(self, mensaje: str) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje


class MacAddressInvalidaError(DominioTelemetriaException):
    """Lanzada cuando la MAC address no cumple con el formato estándar."""


class DispositivoNoEncontradoError(DominioTelemetriaException):
    """Lanzada cuando se intenta operar con un dispositivo que no existe."""


class FormatoMedicionInvalidoError(DominioTelemetriaException):
    """Lanzada cuando los datos de medición son inconsistentes o nulos."""


class FactorPotenciaInvalidoError(DominioTelemetriaException):
    """Lanzada cuando el factor de potencia está fuera de [-1.0, 1.0]."""


class TensionInvalidaError(DominioTelemetriaException):
    """Lanzada cuando un valor de tensión es negativo o fuera de rango físico."""


class LimiteDispositivosExcedidoError(DominioTelemetriaException):
    """Lanzada cuando una organización intenta asociar más dispositivos que los permitidos por su plan."""


class AlertaNoEncontradaError(DominioTelemetriaException):
    """Lanzada cuando se intenta operar con una alerta que no existe."""


class CoordenadaInvalidaError(DominioTelemetriaException):
    """Lanzada cuando una coordenada o dimensión porcentual está fuera del rango [0.0, 100.0]."""


class PlantaNoEncontradaError(DominioTelemetriaException):
    """Lanzada cuando se intenta operar con una planta que no existe."""


class CortePurgaFuturoError(DominioTelemetriaException):
    """Lanzada cuando el corte de purga (corte_hasta) es posterior al instante actual."""


class GranularidadEnergiaInvalidaError(DominioTelemetriaException):
    """Lanzada cuando la granularidad de energía solicitada no es day ni month."""


class ZonaHorariaInvalidaError(DominioTelemetriaException):
    """Lanzada cuando el identificador IANA de zona horaria no existe o es inválido."""


class DispositivoDePlantaDistintaError(DominioTelemetriaException):
    """Lanzada al intentar agregar a un grupo un dispositivo de otra planta."""


class NodoUnifilarNoEncontradoError(DominioTelemetriaException):
    """Lanzada cuando se intenta operar con un nodo del unifilar que no existe en la planta."""


class EstructuraUnifilarInvalidaError(DominioTelemetriaException):
    """Lanzada cuando el árbol del unifilar tiene ids duplicados, padres colgantes o ciclos."""

    def __init__(self, mensaje: str, planta_id: str | None = None) -> None:
        super().__init__(mensaje)
        self.planta_id = planta_id


class CampoGestionadoPorYamlError(DominioTelemetriaException):
    """Lanzada cuando se intenta escribir por API un campo que el YAML declara para ese medidor."""


class CalibracionNoPermitidaError(DominioTelemetriaException):
    """Un usuario que no es de DataMaq intentó cambiar la calibración de un medidor (#328)."""


class CalibracionFueraDeRutaError(DominioTelemetriaException):
    """El campo se cambia por la ruta de calibración, que pide motivo y audita (#328)."""


class TipoInstalacionInvalidoError(DominioTelemetriaException):
    """`tipo_instalacion` con un valor que el código no reconoce (#328)."""


class PlanNoEncontradoError(DominioTelemetriaException):
    """Lanzada al activar/extender una suscripción con un plan_id que no existe en el catálogo."""


class OrganizacionNoEncontradaError(DominioTelemetriaException):
    """Lanzada al operar sobre una organización que no existe en el dato maestro (YAML)."""


class FacturaDistribuidoraIlegibleError(DominioTelemetriaException):
    """Lanzada cuando el parser de PDF no puede extraer un campo obligatorio de la factura."""


class OcrNoDisponibleError(DominioTelemetriaException):
    """Lanzada cuando el motor de OCR no puede utilizarse (no está instalado, no es accesible o le falta el idioma).

    Es un problema del entorno y no del documento: el mensaje solo debe contener datos operativos, nunca el
    texto reconocido ni datos de la factura.
    """


class OcrTiempoExcedidoError(DominioTelemetriaException):
    """Lanzada cuando una ejecución del OCR supera el tiempo máximo permitido.

    El mensaje solo debe contener datos operativos (por ejemplo, el límite en segundos y el número de página),
    nunca el texto reconocido ni datos de la factura.
    """


class FacturaDesbalanceadaError(DominioTelemetriaException):
    """Lanzada cuando una factura no cumple la ecuación contable de balance (tolerancia: |dif| <= 1.00 ARS)."""

    def __init__(self, mensaje: str, diferencia: Decimal | None = None) -> None:
        super().__init__(mensaje)
        self.diferencia = diferencia


class ActivoUnifilarNoEncontradoError(DominioTelemetriaException):
    """Lanzada cuando se intenta operar con un activo unifilar mutable que no existe."""
