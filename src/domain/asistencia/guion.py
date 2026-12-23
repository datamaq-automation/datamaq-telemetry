"""src/domain/asistencia/guion.py — Guion del asistente automático (#325). Determinista, sin IA ni terceros."""

import unicodedata
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum
from zoneinfo import ZoneInfo

import src.domain.asistencia.textos_guion as textos
from src.domain.asistencia.entities import CasoAsistencia, Diagnostico, Hallazgo, OpcionMensaje
from src.domain.asistencia.value_objects import MotivoAsistencia, NivelHallazgo

ZONA = ZoneInfo("America/Argentina/Buenos_Aires")
MAX_OPCIONES = 8
MAX_HALLAZGOS = 5
MAX_DETALLE = 2000
FALLOS_PARA_PASAR = 2

PERSONA = OpcionMensaje(textos.OPCION_PERSONA, "persona")
NO_SE = OpcionMensaje(textos.OPCION_NO_SE_EQUIPO, "equipo:")
ME_ALCANZA = OpcionMensaje(textos.OPCION_ME_ALCANZA, "listo")
_MENU = tuple(OpcionMensaje(titulo, f"motivo:{motivo.value}") for motivo, titulo in textos.MOTIVOS.items())


class PasoGuion(str, Enum):
    MOTIVO = "motivo"
    DETALLE = "detalle"
    PLANTA = "planta"
    EQUIPO = "equipo"
    RESULTADO = "resultado"


class Desenlace(str, Enum):
    SIGUE = "sigue"
    PASA_A_PERSONA = "pasa_a_persona"
    TERMINA = "termina"


@dataclass(frozen=True)
class EstadoGuion:
    """Lo que el asistente ya sabe y la última pregunta que hizo."""

    paso: PasoGuion = PasoGuion.MOTIVO
    pregunta: str = textos.SALUDO
    opciones: tuple[OpcionMensaje, ...] = (*_MENU, PERSONA)
    motivo: MotivoAsistencia | None = None
    planta_id: str | None = None
    dispositivo_id: str | None = None
    equipo_resuelto: bool = False  # también si el cliente no sabe cuál es
    sugerido_id: str | None = None  # el equipo de la pantalla donde estaba
    detalle: str = ""
    fallos: int = 0
    pide_persona: bool = False


@dataclass(frozen=True)
class Turno:
    """`dicho` es lo que se guarda como mensaje del cliente. `None`: eligió una opción que ya no vale."""

    dicho: str | None
    respuesta: str
    estado: EstadoGuion
    desenlace: Desenlace = Desenlace.SIGUE

    @property
    def opciones(self) -> tuple[OpcionMensaje, ...]:
        return self.estado.opciones if self.desenlace is Desenlace.SIGUE else ()


@dataclass(frozen=True)
class Elegible:
    id: str
    nombre: str


class FuentesGuion(ABC):
    """Solo lo que el usuario puede ver."""

    @abstractmethod
    def plantas(self) -> Sequence[Elegible]: ...

    @abstractmethod
    def equipos(self, planta_id: str) -> Sequence[Elegible]: ...

    @abstractmethod
    def diagnosticar(self, planta_id: str, motivo: MotivoAsistencia, dispositivo_id: str | None) -> Diagnostico: ...


def _normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto.casefold())
    return " ".join("".join(c for c in sin_tildes if not unicodedata.combining(c)).split())


def _pide_persona(texto: str) -> bool:
    palabras = _normalizar(texto).strip(".!?¡¿ ").split()
    return len(palabras) <= 6 and bool({"persona", "humano"} & set(palabras))


class GuionAsistencia:
    def __init__(self, fuentes: FuentesGuion) -> None:
        self._fuentes = fuentes

    def elegir(self, estado: EstadoGuion, valor: str) -> Turno:
        """Solo valen las opciones de la última pregunta: un valor viejo o inventado la repite."""
        opcion = next((o for o in estado.opciones if o.valor == valor), None)
        if opcion is None:
            return Turno(None, f"{textos.OPCION_VENCIDA} {estado.pregunta}", estado)
        return self._seguir(self._aplicar(replace(estado, fallos=0), valor), opcion.titulo)

    def escribir(self, estado: EstadoGuion, texto: str) -> Turno:
        buscado = _normalizar(texto)
        opcion = next((o for o in estado.opciones if _normalizar(o.titulo) == buscado), None)
        if opcion is not None:
            return replace(self.elegir(estado, opcion.valor), dicho=texto)
        if _pide_persona(texto):
            return self._seguir(replace(estado, pide_persona=True, fallos=0), texto)
        if estado.paso in (PasoGuion.PLANTA, PasoGuion.EQUIPO):
            return self._buscar(estado, texto, buscado)
        estado = replace(estado, detalle=f"{estado.detalle}\n{texto}".strip()[:MAX_DETALLE])
        if estado.paso is PasoGuion.DETALLE:
            return self._seguir(replace(estado, fallos=0), texto)
        return self._no_entendido(estado, texto, textos.ANOTADO)

    def _aplicar(self, estado: EstadoGuion, valor: str) -> EstadoGuion:
        tipo, _, clave = valor.partition(":")
        if tipo == "persona":
            return replace(estado, pide_persona=True)
        if tipo == "motivo":
            return replace(estado, motivo=MotivoAsistencia(clave))
        if tipo == "planta":
            return replace(estado, planta_id=clave)
        if tipo == "otro_equipo":
            return replace(estado, sugerido_id=None)
        if tipo == "equipo":
            return replace(estado, dispositivo_id=clave or None, equipo_resuelto=True)
        return estado

    def _buscar(self, estado: EstadoGuion, texto: str, buscado: str) -> Turno:
        es_planta = estado.paso is PasoGuion.PLANTA
        elegibles = self._fuentes.plantas() if es_planta else self._fuentes.equipos(estado.planta_id or "")
        coincidencias = [e for e in elegibles if buscado and buscado in _normalizar(e.nombre)]
        exactas = [e for e in coincidencias if _normalizar(e.nombre) == buscado]
        if len(exactas) == 1:
            coincidencias = exactas
        tipo, extras = ("planta", (PERSONA,)) if es_planta else ("equipo", (NO_SE, PERSONA))
        if len(coincidencias) == 1:
            return self._seguir(self._aplicar(replace(estado, fallos=0), f"{tipo}:{coincidencias[0].id}"), texto)
        if 1 < len(coincidencias) <= MAX_OPCIONES - len(extras):
            opciones = (*_opciones(coincidencias, tipo), *extras)
            estado = replace(estado, fallos=0, pregunta=textos.VARIAS_COINCIDENCIAS, opciones=opciones)
            return Turno(texto, estado.pregunta, estado)
        return self._no_entendido(estado, texto, textos.SIN_COINCIDENCIAS)

    def _no_entendido(self, estado: EstadoGuion, texto: str, aviso: str) -> Turno:
        estado = replace(estado, fallos=estado.fallos + 1)
        if estado.fallos >= FALLOS_PARA_PASAR and not estado.pide_persona:
            return self._seguir(replace(estado, pide_persona=True, fallos=0), texto)
        pregunta = textos.PREGUNTA_MOTIVO if estado.paso is PasoGuion.MOTIVO else estado.pregunta
        return Turno(texto, f"{aviso} {pregunta}", replace(estado, pregunta=pregunta))

    def _seguir(self, estado: EstadoGuion, dicho: str) -> Turno:
        """Pregunta lo primero que falte. Para pasar a una persona solo hace falta la planta: define quién ve el caso."""
        if estado.paso is PasoGuion.RESULTADO and not estado.pide_persona:
            return Turno(dicho, textos.CIERRE, estado, Desenlace.TERMINA)
        motivo = estado.motivo
        if not estado.pide_persona:
            if motivo is None:
                return self._preguntar(estado, dicho, PasoGuion.MOTIVO, textos.PREGUNTA_MOTIVO, (*_MENU, PERSONA))
            if not motivo.revisa_equipos and not estado.detalle:
                return self._preguntar(estado, dicho, PasoGuion.DETALLE, textos.PREGUNTA_DETALLE, (PERSONA,))
        plantas = self._fuentes.plantas()
        if not plantas:
            return Turno(dicho, textos.SIN_PLANTAS, estado, Desenlace.TERMINA)
        if estado.planta_id not in {p.id for p in plantas}:
            if len(plantas) > 1:
                return self._preguntar_planta(estado, dicho, plantas)
            estado = replace(estado, planta_id=plantas[0].id)
        if estado.pide_persona or motivo is None or not motivo.revisa_equipos:
            return Turno(dicho, textos.PASE, estado, Desenlace.PASA_A_PERSONA)
        return self._seguir_con_equipo(estado, dicho, motivo, estado.planta_id or "")

    def _seguir_con_equipo(self, estado: EstadoGuion, dicho: str, motivo: MotivoAsistencia, planta_id: str) -> Turno:
        equipos = {e.id: e for e in self._fuentes.equipos(planta_id)}
        if estado.dispositivo_id is not None and estado.dispositivo_id not in equipos:
            estado = replace(estado, dispositivo_id=None, equipo_resuelto=False)
        if not estado.equipo_resuelto and len(equipos) > 1:
            sugerido = equipos.get(estado.sugerido_id or "")
            if sugerido is None:
                return self._preguntar_equipo(estado, dicho, list(equipos.values()))
            opciones = (
                OpcionMensaje(textos.OPCION_SI, f"equipo:{sugerido.id}"),
                OpcionMensaje(textos.OPCION_OTRO_EQUIPO, "otro_equipo"),
                PERSONA,
            )
            pregunta = textos.CONFIRMAR_EQUIPO.format(equipo=sugerido.nombre)
            return self._preguntar(estado, dicho, PasoGuion.EQUIPO, pregunta, opciones)
        if not estado.equipo_resuelto:
            estado = replace(estado, dispositivo_id=next(iter(equipos), None), equipo_resuelto=True)
        diagnostico = self._fuentes.diagnosticar(planta_id, motivo, estado.dispositivo_id)
        turno = self._preguntar(estado, dicho, PasoGuion.RESULTADO, textos.PREGUNTA_RESULTADO, (ME_ALCANZA, PERSONA))
        return replace(turno, respuesta=f"{describir(motivo, diagnostico)}\n\n{textos.PREGUNTA_RESULTADO}")

    def _preguntar_planta(self, estado: EstadoGuion, dicho: str, plantas: Sequence[Elegible]) -> Turno:
        if len(plantas) >= MAX_OPCIONES:
            return self._preguntar(estado, dicho, PasoGuion.PLANTA, textos.PREGUNTA_PLANTA_POR_NOMBRE, (PERSONA,))
        opciones = (*_opciones(plantas, "planta"), PERSONA)
        return self._preguntar(estado, dicho, PasoGuion.PLANTA, textos.PREGUNTA_PLANTA, opciones)

    def _preguntar_equipo(self, estado: EstadoGuion, dicho: str, equipos: Sequence[Elegible]) -> Turno:
        if len(equipos) > MAX_OPCIONES - 2:
            return self._preguntar(estado, dicho, PasoGuion.EQUIPO, textos.PREGUNTA_EQUIPO_POR_NOMBRE, (NO_SE, PERSONA))
        opciones = (*_opciones(equipos, "equipo"), NO_SE, PERSONA)
        return self._preguntar(estado, dicho, PasoGuion.EQUIPO, textos.PREGUNTA_EQUIPO, opciones)

    @staticmethod
    def _preguntar(
        estado: EstadoGuion, dicho: str, paso: PasoGuion, pregunta: str, opciones: tuple[OpcionMensaje, ...]
    ) -> Turno:
        return Turno(dicho, pregunta, replace(estado, paso=paso, pregunta=pregunta, opciones=opciones))


def _opciones(elegibles: Sequence[Elegible], tipo: str) -> tuple[OpcionMensaje, ...]:
    return tuple(OpcionMensaje(e.nombre, f"{tipo}:{e.id}") for e in elegibles)


def describir(motivo: MotivoAsistencia, diagnostico: Diagnostico) -> str:
    """Primero lo que no está bien. La sugerencia va solo si hay algo que mirar."""
    normales = (NivelHallazgo.OK, NivelHallazgo.INFORMATIVO)
    hallazgos = sorted(diagnostico.hallazgos, key=lambda h: h.nivel in normales)
    lineas = [textos.INTRO_RESULTADO, *_lineas(hallazgos)]
    sugerencia = textos.SUGERENCIAS.get(motivo)
    if sugerencia and any(h.nivel is not NivelHallazgo.OK for h in hallazgos):
        lineas += ["", sugerencia]
    return "\n".join(lineas)


def describir_ficha(planta: str, caso: CasoAsistencia) -> str:
    """Datos del pedido para quien contesta. La planta va primero: es lo que se lee en la vista previa."""
    lineas = [f"Planta: {planta}"]
    if caso.dispositivo_nombre:
        lineas.append(f"Equipo: {caso.dispositivo_nombre}")
    lineas += [f"Motivo: {textos.MOTIVOS[caso.pedido.motivo]}", f"Pedido: {caso.pedido.descripcion}"]
    if caso.diagnostico.hallazgos:
        lineas += ["Diagnóstico al abrir el caso:", *_lineas(caso.diagnostico.hallazgos)]
    return "\n".join(lineas)


def _lineas(hallazgos: Sequence[Hallazgo]) -> list[str]:
    lineas = [_linea(h) for h in hallazgos[:MAX_HALLAZGOS]]
    if len(hallazgos) > MAX_HALLAZGOS:
        lineas.append(textos.MAS_HALLAZGOS.format(cantidad=len(hallazgos) - MAX_HALLAZGOS))
    return lineas


def _linea(hallazgo: Hallazgo) -> str:
    equipo = f"{hallazgo.dispositivo_nombre}: " if hallazgo.dispositivo_nombre else ""
    return f"- {equipo}{hallazgo.texto}{_hora(hallazgo.medido_en)}"


def _hora(momento: datetime | None) -> str:
    return f" ({momento.astimezone(ZONA):%d/%m %H:%M})" if momento else ""
