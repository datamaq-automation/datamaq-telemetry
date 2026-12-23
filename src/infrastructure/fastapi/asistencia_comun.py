"""src/infrastructure/fastapi/asistencia_comun.py — Identidad, permisos y respuestas de las rutas de asistencia."""

from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from src.application.dtos.asistencia_dto import (
    CasoDTO,
    CasoResumenDTO,
    ConversacionDTO,
    DiagnosticoDTO,
    LimiteDeMensajesDTO,
    MensajeDTO,
)
from src.application.dtos.auth_dto import PlantaAccesoDTO
from src.application.use_cases.asistencia.gestionar_casos import ActorAsistencia
from src.application.use_cases.asistencia.gestionar_mensajes import ConsultarMensajesUseCase
from src.application.use_cases.gestionar_acceso_plantas import GestionarAccesoPlantasUseCase
from src.domain.asistencia.conversacion import Conversacion
from src.domain.asistencia.entities import CasoAsistencia, MensajeAsistencia
from src.domain.asistencia.exceptions import (
    CanalApagadoError,
    CasoNoEncontradoError,
    ClaveEnvioReutilizadaError,
    ConversacionCerradaError,
    ConversacionNoEncontradaError,
    DominioAsistenciaError,
    EquipoNoEncontradoError,
    LimiteDeCasosError,
    LimiteDeMensajesError,
)
from src.domain.auth.ports import RepositorioUsuariosPort
from src.domain.auth.rbac import POLITICA_SESION_PROPIA, evaluar_acceso
from src.infrastructure.fastapi.auditoria_superadmin import auditar_lectura_superadmin
from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case, get_usuarios_repository
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.dependencies_asistencia import get_consultar_mensajes_use_case
from src.infrastructure.fastapi.ip_cliente import extraer_ip_cliente

Claims = Annotated[dict[str, Any], Depends(get_usuario_actual)]
AccesoPlantas = Annotated[GestionarAccesoPlantasUseCase, Depends(get_acceso_plantas_use_case)]


def exigir_sesion_propia(claims: Claims) -> None:
    if not evaluar_acceso(claims, POLITICA_SESION_PROPIA):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="forbidden")


def _actor(claims: Claims, request: Request) -> ActorAsistencia:
    email = claims.get("email") or claims.get("usuario")
    return ActorAsistencia(str(claims.get("sub") or ""), str(email) if email else None, extraer_ip_cliente(request))


Actor = Annotated[ActorAsistencia, Depends(_actor)]


def _plantas_visibles(claims: Claims, acceso_plantas: AccesoPlantas) -> dict[str, PlantaAccesoDTO]:
    usuario_id, rol = str(claims.get("sub") or "") or None, str(claims.get("rol") or "")
    return {p.id: p for p in acceso_plantas.resolver(usuario_id, rol, claims.get("org"))}


Plantas = Annotated[dict[str, PlantaAccesoDTO], Depends(_plantas_visibles)]


def error_http(exc: DominioAsistenciaError) -> HTTPException:
    if isinstance(exc, EquipoNoEncontradoError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="dispositivo_no_encontrado")
    if isinstance(exc, CasoNoEncontradoError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="caso_no_encontrado")
    if isinstance(exc, ConversacionNoEncontradaError):
        return HTTPException(status.HTTP_404_NOT_FOUND, detail="conversacion_no_encontrada")
    if isinstance(exc, ConversacionCerradaError):
        return HTTPException(status.HTTP_409_CONFLICT, detail="conversacion_cerrada")
    if isinstance(exc, ClaveEnvioReutilizadaError):
        return HTTPException(status.HTTP_409_CONFLICT, detail="clave_envio_reutilizada")
    if isinstance(exc, CanalApagadoError):
        return HTTPException(status.HTTP_409_CONFLICT, detail="canal_apagado")
    if isinstance(exc, LimiteDeCasosError):
        espera = {"Retry-After": str(exc.segundos_restantes)}
        return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail="limite_de_casos", headers=espera)
    raise exc


def respuesta_por_limite(exc: LimiteDeMensajesError) -> JSONResponse:
    """Los segundos van también en el cuerpo: la app no lee la cabecera."""
    return JSONResponse(
        LimiteDeMensajesDTO(segundos=exc.segundos_restantes).model_dump(),
        status.HTTP_429_TOO_MANY_REQUESTS,
        {"Retry-After": str(exc.segundos_restantes)},
    )


class VistaCasos:
    """Arma las respuestas según quién mira: qué plantas ve, qué leyó y si puede escribir."""

    def __init__(
        self,
        claims: Claims,
        plantas: Plantas,
        usuarios: Annotated[RepositorioUsuariosPort, Depends(get_usuarios_repository)],
        mensajes: Annotated[ConsultarMensajesUseCase, Depends(get_consultar_mensajes_use_case)],
        request: Request,
    ) -> None:
        self._claims = claims
        self._plantas = plantas
        self._usuarios = usuarios
        self.mensajes = mensajes
        self._request = request
        self.usuario_id = str(claims.get("sub") or "")
        self.es_superadmin = claims.get("rol") == "superadmin"

    @property
    def plantas_visibles(self) -> set[str] | None:
        """`None` para el superadmin: también ve los casos de una planta que ya no está cargada."""
        return None if self.es_superadmin else set(self._plantas)

    @property
    def lector(self) -> str | None:
        """El superadmin contesta desde Chatwoot: no tiene respuestas por leer."""
        return None if self.es_superadmin else self.usuario_id

    @property
    def nombres_plantas(self) -> dict[str, str]:
        return {p.id: p.nombre for p in self._plantas.values()}

    @property
    def puede_escribir(self) -> bool:
        """El superadmin contesta desde Chatwoot, y un token de acceso no es una persona."""
        propia = evaluar_acceso(self._claims, POLITICA_SESION_PROPIA)
        return self.mensajes.canal_encendido and not self.es_superadmin and propia

    def nombre_planta(self, planta_id: str) -> str:
        return self._plantas[planta_id].nombre if planta_id in self._plantas else planta_id

    def resumenes(self, casos: list[CasoAsistencia]) -> list[CasoResumenDTO]:
        sin_leer = self.mensajes.sin_leer([c.id for c in casos], self.lector)
        return [
            CasoResumenDTO.desde_caso(c, self.nombre_planta(c.pedido.planta_id), self.usuario_id, sin_leer.get(c.id, 0))
            for c in casos
        ]

    def detalle(self, caso: CasoAsistencia) -> CasoDTO:
        (resumen,) = self.resumenes([caso])
        autor = self._usuarios.obtener_por_id(caso.pedido.usuario_id) if self.es_superadmin else None
        return CasoDTO(
            **resumen.model_dump(),
            descripcion=caso.pedido.descripcion,
            diagnostico=DiagnosticoDTO.model_validate(caso.diagnostico),
            creado_por=autor.usuario if autor else None,
            mensajes=self._mensajes(self.mensajes.listar(caso.id)),
            puede_escribir=self.puede_escribir,
            origen=caso.origen,
        )

    def conversacion(self, conversacion: Conversacion) -> ConversacionDTO:
        return ConversacionDTO(
            id=conversacion.id,
            atiende=conversacion.atiende,
            mensajes=self._mensajes(self.mensajes.listar_conversacion(conversacion.id)),
            puede_escribir=self.puede_escribir and conversacion.cerrada_en is None,
            caso_id=conversacion.caso_id,
        )

    def _mensajes(self, mensajes: list[MensajeAsistencia]) -> list[MensajeDTO]:
        return [MensajeDTO.desde_mensaje(m, self.usuario_id) for m in mensajes]

    def auditar_lectura(self, casos: list[CasoAsistencia]) -> None:
        """Un evento por organización cuyos casos leyó un superadmin."""
        por_organizacion: dict[str, list[str]] = {}
        for caso in casos:
            planta = self._plantas.get(caso.pedido.planta_id)
            if planta and planta.organizacion_id:
                por_organizacion.setdefault(planta.organizacion_id, []).append(caso.id)
        for organizacion_id, ids in por_organizacion.items():
            recurso_id = ids[0] if len(ids) == 1 else None
            auditar_lectura_superadmin(
                self._claims,
                organizacion_id,
                "asistencia_caso",
                recurso_id,
                request=self._request,
                detalle={"casos": ids},
            )


Vista = Annotated[VistaCasos, Depends(VistaCasos)]
