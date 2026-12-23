"""src/application/dtos/asistencia_dto.py — DTOs de la asistencia técnica (#321)."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from src.application.dtos.tipos import FechaHoraUTC
from src.domain.asistencia.entities import CasoAsistencia, MensajeAsistencia
from src.domain.asistencia.value_objects import (
    AutorMensaje,
    EntregaMensaje,
    EstadoCaso,
    MotivoAsistencia,
    NivelHallazgo,
    OrigenCaso,
    QuienAtiende,
)


class DiagnosticarRequestDTO(BaseModel):
    planta_id: str = Field(min_length=1, max_length=64)
    motivo: MotivoAsistencia
    dispositivo_id: str | None = Field(
        default=None, min_length=1, max_length=64, description="Sin equipo, se revisan todos los de la planta"
    )


class HallazgoDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    codigo: str = Field(description="Identificador estable del hallazgo")
    nivel: NivelHallazgo
    texto: str
    dispositivo_id: str | None
    dispositivo_nombre: str | None
    medido_en: FechaHoraUTC | None


class DiagnosticoDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    hallazgos: list[HallazgoDTO]
    sugerencia: str
    evaluado_en: FechaHoraUTC


class CrearCasoRequestDTO(DiagnosticarRequestDTO):
    """El diagnóstico lo calcula el servidor: si el pedido trae uno, se ignora."""

    descripcion: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    clave_envio: UUID = Field(description="La genera la app por formulario: repetirla devuelve el mismo caso")


class CambiarEstadoCasoRequestDTO(BaseModel):
    estado: EstadoCaso


class FiltroCasosDTO(BaseModel):
    estado: EstadoCaso | None = None
    planta_id: str | None = Field(default=None, min_length=1, max_length=64)
    limite: int = Field(default=50, ge=1, le=200)


TextoMensaje = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class EnviarMensajeRequestDTO(BaseModel):
    texto: TextoMensaje
    clave_envio: UUID = Field(description="La genera la app por mensaje: repetirla no lo duplica")


class MarcarLeidoRequestDTO(BaseModel):
    hasta_mensaje_id: str = Field(pattern=r"^[0-9]{1,18}$")


class SinLeerDTO(BaseModel):
    casos: int = Field(description="Casos con respuestas de DataMaq que el usuario no leyó")


class LimiteDeMensajesDTO(BaseModel):
    detail: Literal["limite_de_mensajes"] = "limite_de_mensajes"
    segundos: int


AutorVisto = Literal["yo", "otra_persona", "asistente", "datamaq"]


class OpcionDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    titulo: str
    valor: str = Field(description="Opaco: se devuelve tal cual al elegir")


class MensajeDTO(BaseModel):
    id: str = Field(description="Opaco: el orden es el de la lista")
    autor: AutorVisto
    texto: str = Field(description="Texto plano, sin formato")
    creado_en: FechaHoraUTC
    entrega: EntregaMensaje
    opciones: list[OpcionDTO] = Field(default_factory=list, description="Valen solo las del último mensaje")

    @classmethod
    def desde_mensaje(cls, mensaje: MensajeAsistencia, usuario_id: str) -> "MensajeDTO":
        autor: AutorVisto = "otra_persona"
        if mensaje.autor is AutorMensaje.DATAMAQ:
            autor = "datamaq"
        elif mensaje.autor is AutorMensaje.ASISTENTE:
            autor = "asistente"
        elif mensaje.usuario_id == usuario_id:
            autor = "yo"
        return cls(
            id=str(mensaje.id),
            autor=autor,
            texto=mensaje.texto,
            creado_en=mensaje.creado_en,
            entrega=mensaje.entrega,
            opciones=[OpcionDTO.model_validate(o) for o in mensaje.opciones],
        )


class CasoResumenDTO(BaseModel):
    id: str
    planta_id: str
    planta_nombre: str
    dispositivo_id: str | None
    dispositivo_nombre: str | None
    motivo: MotivoAsistencia
    estado: EstadoCaso
    creado_en: FechaHoraUTC
    actualizado_en: FechaHoraUTC
    creado_por_mi: bool
    respuestas_sin_leer: int = 0

    @classmethod
    def desde_caso(
        cls, caso: CasoAsistencia, planta_nombre: str, usuario_id: str, sin_leer: int = 0
    ) -> "CasoResumenDTO":
        return cls(
            id=caso.id,
            planta_id=caso.pedido.planta_id,
            planta_nombre=planta_nombre,
            dispositivo_id=caso.pedido.dispositivo_id,
            dispositivo_nombre=caso.dispositivo_nombre,
            motivo=caso.pedido.motivo,
            estado=caso.estado,
            creado_en=caso.creado_en,
            actualizado_en=caso.actualizado_en,
            creado_por_mi=caso.pedido.usuario_id == usuario_id,
            respuestas_sin_leer=sin_leer,
        )


class CasoDTO(CasoResumenDTO):
    descripcion: str
    diagnostico: DiagnosticoDTO
    creado_por: str | None = Field(description="Correo de quien lo abrió. Solo lo recibe `superadmin`")
    mensajes: list[MensajeDTO] = Field(default_factory=list, description="Del más viejo al más nuevo")
    puede_escribir: bool = Field(default=False, description="Falso con el canal apagado y para `superadmin`")
    origen: OrigenCaso = Field(
        default=OrigenCaso.FORMULARIO, description="Con `asistente`, la descripción ya está entre los mensajes"
    )


class ConversarRequestDTO(BaseModel):
    texto: TextoMensaje | None = None
    valor: str | None = Field(default=None, min_length=1, max_length=100, description="El de la opción elegida")
    clave_envio: UUID = Field(description="La genera la app por mensaje: repetirla no lo duplica")

    @model_validator(mode="after")
    def exactamente_uno(self) -> "ConversarRequestDTO":
        if (self.texto is None) == (self.valor is None):
            raise ValueError("Va `texto` o `valor`, uno solo")
        return self


class ContextoPantallaDTO(BaseModel):
    planta_id: str | None = Field(default=None, max_length=64)
    dispositivo_id: str | None = Field(default=None, max_length=64)


class EmpezarConversacionRequestDTO(ConversarRequestDTO):
    contexto: ContextoPantallaDTO = Field(
        default_factory=ContextoPantallaDTO,
        description="La pantalla donde está el cliente. Lo que no puede ver se ignora",
    )


class ConversacionDTO(BaseModel):
    id: str
    atiende: QuienAtiende
    mensajes: list[MensajeDTO]
    puede_escribir: bool
    caso_id: str | None = Field(description="Cuando existe, se sigue por las rutas del caso")


class InicioAsistenciaDTO(BaseModel):
    disponible: bool
    texto: str = ""
    opciones: list[OpcionDTO] = Field(default_factory=list)
    conversacion: ConversacionDTO | None = Field(default=None, description="La que el usuario dejó sin terminar")
