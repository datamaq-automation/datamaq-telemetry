"""src/domain/asistencia/exceptions.py — Excepciones de la asistencia técnica (#321)."""


class DominioAsistenciaError(Exception):
    """Base de los errores del dominio de asistencia."""


class EquipoNoEncontradoError(DominioAsistenciaError):
    """El equipo no existe o no pertenece a la planta: no se distingue, para no revelar cuál es el caso."""


class CasoNoEncontradoError(DominioAsistenciaError):
    """El caso no existe o es de una planta que el usuario no puede ver."""


class CasoDuplicadoError(DominioAsistenciaError):
    """Ya hay un caso del mismo usuario con esa clave de envío."""


class ClaveEnvioReutilizadaError(DominioAsistenciaError):
    """La clave ya se usó para un pedido con otros datos."""


class LimiteDeCasosError(DominioAsistenciaError):
    def __init__(self, segundos_restantes: int) -> None:
        super().__init__("Límite de casos alcanzado")
        self.segundos_restantes = segundos_restantes


class CanalApagadoError(DominioAsistenciaError):
    """No hay dónde contestar los casos: el cliente no puede escribir."""


class ConversacionNoEncontradaError(DominioAsistenciaError):
    """No existe o no es del usuario: el mensaje no distingue los dos casos."""


class ConversacionCerradaError(DominioAsistenciaError):
    """Terminó sin caso. Para escribir hay que empezar otra."""


class LimiteDeMensajesError(DominioAsistenciaError):
    def __init__(self, segundos_restantes: int) -> None:
        super().__init__("Límite de mensajes alcanzado")
        self.segundos_restantes = segundos_restantes
