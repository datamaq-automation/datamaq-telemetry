"""src/domain/cargas/exceptions.py."""


class DominioCargasException(Exception):
    """Excepción base del dominio de desagregación de cargas."""

    def __init__(self, mensaje: str) -> None:
        super().__init__(mensaje)
        self.mensaje = mensaje


class CargaNoEncontradaError(DominioCargasException):
    """Lanzada cuando se intenta operar con una carga que no existe."""


class CargaDuplicadaError(DominioCargasException):
    """Lanzada al registrar dos cargas con el mismo nombre bajo el mismo dispositivo."""


class FirmaCargaInvalidaError(DominioCargasException):
    """Lanzada cuando una firma declarada manualmente no describe una carga física posible."""


class CampanaNoEncontradaError(DominioCargasException):
    """Lanzada cuando se intenta operar con una campaña de caracterización que no existe."""


class CampanaEnCursoError(DominioCargasException):
    """Lanzada al abrir una campaña sobre un medidor que ya tiene una en curso.

    Dos campañas simultáneas sobre el mismo medidor medirían la misma señal agregada y
    ninguna de las dos podría atribuirse su parte.
    """


class CampanaYaCerradaError(DominioCargasException):
    """Lanzada al finalizar o descartar una campaña que ya no está en curso."""


class DuracionCampanaInvalidaError(DominioCargasException):
    """Lanzada cuando la duración pedida no alcanza para medir nada o es desmedida."""


class IntervaloActividadNoEncontradoError(DominioCargasException):
    """Lanzada cuando se intenta corregir un intervalo de actividad que no existe."""


class DescubridorNoDisponibleError(DominioCargasException):
    """Lanzada cuando el servicio externo de descubrimiento de cargas no responde."""


class LecturasExcedenLimiteError(DominioCargasException):
    """Lanzada cuando la extracción de un día supera el máximo de filas permitido.

    Se falla en vez de devolver un corte: un día truncado en silencio entregaría una
    atribución con huecos que nadie vería.
    """


class FirmaNoConfirmableError(DominioCargasException):
    """Lanzada al confirmar una firma que no es INFERIDA o que no existe.

    Solo una firma inferida por el motor pasa a CONFIRMADA: una CHAPA o una CAMPANA ya tiene
    otro origen, y una carga sin firma no tiene nada que confirmar. Se traduce a 409.
    """


class SinFirmasConfirmadasError(DominioCargasException):
    """Lanzada al exportar firmas de un medidor que no tiene ninguna `CONFIRMADA`.

    Se falla en vez de escribir un catálogo vacío: datamaq-ml rechaza `[]` (código 2), y un
    archivo vacío esconde que nadie confirmó firmas todavía.
    """


class CanalAutomateInvalidoError(DominioCargasException):
    """Lanzada cuando un canal de autómata está fuera de 1 a 12, falta el equipo, o el nivel activo no es 0 ni 1."""


class CanalAutomateYaAsignadoError(DominioCargasException):
    """Lanzada al asignar a una carga un canal que otra carga del mismo autómata ya usa."""
