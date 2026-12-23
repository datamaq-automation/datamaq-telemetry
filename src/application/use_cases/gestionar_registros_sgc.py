"""src/application/use_cases/gestionar_registros_sgc.py — Registros FR-15 y FR-17 del SGC (#260)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from src.application.dtos.audit_dto import RegistrarAuditLogDTO
from src.application.dtos.sgc_registros_dto import (
    ActorSgcDTO,
    CampoPlantillaSgcDTO,
    CrearRegistroSgcRequestDTO,
    FiltroRegistrosSgcDTO,
    PlantillaSgcResponseDTO,
    RegistroSgcResponseDTO,
)
from src.application.use_cases.gestionar_auditoria import RegistrarEventoAuditoriaUseCase
from src.domain.sgc.exceptions import RegistroNoEncontradoError, RegistroNoReemplazableError
from src.domain.sgc.plantillas_registros import TipoRegistroSgc, plantilla_vigente
from src.domain.sgc.ports import RepositorioRegistrosSgcPort
from src.domain.sgc.registros import RegistroSgc
from src.domain.sgc.validacion_registros import recepcion_pendiente


def _a_dto(registro: RegistroSgc, reemplazado_por_id: str | None = None) -> RegistroSgcResponseDTO:
    return RegistroSgcResponseDTO(
        id=registro.id,
        tipo=registro.tipo,
        plantilla_version=registro.plantilla_version,
        planta_id=registro.planta_id,
        dispositivo_id=registro.dispositivo_id,
        estado=registro.estado,
        datos=dict(registro.datos),
        creado_por=registro.creado_por,
        creado_en=registro.creado_en,
        actualizado_en=registro.actualizado_en,
        cerrado_por=registro.cerrado_por,
        cerrado_en=registro.cerrado_en,
        motivo_no_liberado=registro.motivo_no_liberado,
        reemplaza_a_id=registro.reemplaza_a_id,
        motivo_reemplazo=registro.motivo_reemplazo,
        reemplazado_por_id=reemplazado_por_id,
        recepcion_pendiente=recepcion_pendiente(registro.datos),
        sha256=registro.sha256,
        integridad_verificada=registro.integridad_verificada,
    )


class GestionarRegistrosSgcUseCase:
    """La auditoría se registra al final de cada escritura y confirma la transacción: van juntas o no va ninguna."""

    def __init__(self, repo: RepositorioRegistrosSgcPort, auditoria: RegistrarEventoAuditoriaUseCase) -> None:
        self._repo = repo
        self._auditoria = auditoria

    @staticmethod
    def plantilla(tipo: TipoRegistroSgc) -> PlantillaSgcResponseDTO:
        plantilla = plantilla_vigente(tipo)
        return PlantillaSgcResponseDTO(
            tipo=plantilla.tipo,
            version=plantilla.version,
            titulo=plantilla.titulo,
            campos=[
                CampoPlantillaSgcDTO(
                    clave=c.clave,
                    seccion=c.seccion,
                    etiqueta=c.etiqueta,
                    tipo=c.tipo,
                    exigencia=c.exigencia,
                    opciones=list(c.opciones),
                )
                for c in plantilla.campos
            ],
        )

    def crear(self, dto: CrearRegistroSgcRequestDTO, actor: ActorSgcDTO) -> RegistroSgcResponseDTO:
        registro = RegistroSgc.crear(
            registro_id=str(uuid.uuid4()),
            tipo=dto.tipo,
            planta_id=dto.planta_id,
            dispositivo_id=dto.dispositivo_id,
            datos=dto.datos,
            actor=actor.nombre,
            ahora=datetime.now(timezone.utc),
        )
        self._repo.agregar(registro)
        self._auditar("SGC_REGISTRO_CREADO", registro, actor, campos=sorted(registro.datos))
        return _a_dto(registro)

    def editar(self, registro_id: str, cambios: dict[str, Any], actor: ActorSgcDTO) -> RegistroSgcResponseDTO:
        registro = self._obtener_para_escribir(registro_id).editar(cambios, datetime.now(timezone.utc))
        self._repo.actualizar(registro)
        self._auditar("SGC_REGISTRO_EDITADO", registro, actor, campos=sorted(cambios))
        return _a_dto(registro)

    def liberar(self, registro_id: str, actor: ActorSgcDTO) -> RegistroSgcResponseDTO:
        registro = self._obtener_para_escribir(registro_id).liberar(actor.nombre, datetime.now(timezone.utc))
        self._repo.actualizar(registro)
        self._auditar("SGC_REGISTRO_LIBERADO", registro, actor, sha256=registro.sha256)
        return _a_dto(registro)

    def no_liberar(self, registro_id: str, motivo: str, actor: ActorSgcDTO) -> RegistroSgcResponseDTO:
        registro = self._obtener_para_escribir(registro_id).no_liberar(motivo, actor.nombre, datetime.now(timezone.utc))
        self._repo.actualizar(registro)
        self._auditar("SGC_REGISTRO_NO_LIBERADO", registro, actor, sha256=registro.sha256, motivo=motivo)
        return _a_dto(registro)

    def reemplazar(self, registro_id: str, motivo: str, actor: ActorSgcDTO) -> RegistroSgcResponseDTO:
        original = self._obtener_para_escribir(registro_id)
        existente = self._repo.reemplazos_de([registro_id]).get(registro_id)
        if existente is not None:
            raise RegistroNoReemplazableError(f"El registro ya fue reemplazado por {existente}.")
        nuevo = original.crear_reemplazo(
            registro_id=str(uuid.uuid4()), motivo=motivo, actor=actor.nombre, ahora=datetime.now(timezone.utc)
        )
        self._repo.agregar(nuevo)
        self._auditar("SGC_REGISTRO_REEMPLAZADO", nuevo, actor, reemplaza_a_id=registro_id, motivo=motivo)
        return _a_dto(nuevo)

    def obtener(self, registro_id: str) -> RegistroSgcResponseDTO:
        registro = self._repo.obtener(registro_id)
        if registro is None:
            raise RegistroNoEncontradoError(registro_id)
        return _a_dto(registro, self._repo.reemplazos_de([registro_id]).get(registro_id))

    def listar(self, filtro: FiltroRegistrosSgcDTO) -> list[RegistroSgcResponseDTO]:
        registros = self._repo.listar(
            tipo=filtro.tipo,
            estado=filtro.estado,
            planta_id=filtro.planta_id,
            dispositivo_id=filtro.dispositivo_id,
            limite=filtro.limite,
            offset=filtro.offset,
        )
        reemplazos = self._repo.reemplazos_de([r.id for r in registros])
        return [_a_dto(r, reemplazos.get(r.id)) for r in registros]

    def _obtener_para_escribir(self, registro_id: str) -> RegistroSgc:
        registro = self._repo.obtener(registro_id, bloquear=True)
        if registro is None:
            raise RegistroNoEncontradoError(registro_id)
        return registro

    def _auditar(self, accion: str, registro: RegistroSgc, actor: ActorSgcDTO, **detalle: Any) -> None:
        """Guarda qué campos cambiaron, no sus valores: pueden tener datos del cliente."""
        self._auditoria.ejecutar(
            RegistrarAuditLogDTO(
                actor_usuario_id=actor.usuario_id,
                actor_email=actor.nombre,
                actor_ip=actor.ip,
                accion=accion,
                categoria="SGC",
                resultado="EXITO",
                recurso_tipo="sgc_registro",
                recurso_id=registro.id,
                metadatos={
                    "tipo": registro.tipo.value,
                    "planta_id": registro.planta_id,
                    "dispositivo_id": registro.dispositivo_id,
                    **detalle,
                },
            )
        )
