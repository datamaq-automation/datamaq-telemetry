"""src/domain/asistencia/value_objects.py — Motivos, niveles y estados de la asistencia técnica (#321)."""

from enum import Enum


class MotivoAsistencia(str, Enum):
    SIN_DATOS = "sin_datos"
    MEDICION_DUDOSA = "medicion_dudosa"
    ALARMA = "alarma"
    USO_DE_LA_APP = "uso_de_la_app"
    OTRO = "otro"

    @property
    def revisa_equipos(self) -> bool:
        return self in (MotivoAsistencia.SIN_DATOS, MotivoAsistencia.MEDICION_DUDOSA, MotivoAsistencia.ALARMA)


class NivelHallazgo(str, Enum):
    """`ok` es algo comprobado; `informativo` es un dato que se muestra sin decir si es correcto."""

    OK = "ok"
    INFORMATIVO = "informativo"
    ATENCION = "atencion"
    PROBLEMA = "problema"
    SIN_DATO = "sin_dato"


class EstadoCaso(str, Enum):
    """Se puede pasar de un estado a cualquier otro: un caso resuelto se puede reabrir."""

    ABIERTO = "abierto"
    EN_CURSO = "en_curso"
    RESUELTO = "resuelto"


class ResultadoAviso(str, Enum):
    PENDIENTE = "pendiente"
    ENVIADO = "enviado"
    FALLIDO = "fallido"
    SIN_CONFIGURAR = "sin_configurar"


class AutorMensaje(str, Enum):
    CLIENTE = "cliente"
    ASISTENTE = "asistente"  # el robot
    DATAMAQ = "datamaq"  # una persona


class EntregaMensaje(str, Enum):
    """`pendiente`: está guardado, pero DataMaq todavía no lo recibió."""

    PENDIENTE = "pendiente"
    ENTREGADO = "entregado"


class OrigenCaso(str, Enum):
    """`asistente`: la descripción ya está entre los mensajes de la conversación."""

    FORMULARIO = "formulario"
    ASISTENTE = "asistente"


class QuienAtiende(str, Enum):
    ASISTENTE = "asistente"
    PERSONA = "persona"
