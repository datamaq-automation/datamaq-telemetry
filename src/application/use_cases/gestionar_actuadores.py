"""src/application/use_cases/gestionar_actuadores.py."""

import uuid
from datetime import datetime, timezone
from typing import Any, cast

from src.application.dtos.actuador_dto import (
    ActuadorCreateDTO,
    ActuadorResponseDTO,
    ActuadorUpdateDTO,
    ComandoActuadorDTO,
)
from src.domain.notificaciones.entities import (
    AccionDisparo,
    ActuadorIoT,
    EstadoActuador,
    TipoActuador,
)
from src.domain.notificaciones.ports import (
    PublicadorAlarmaPort,
    RepositorioActuadoresPort,
)
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.domain.telemetria.ports import RepositorioOrganizacionesPort


class GestionarActuadoresUseCase:
    """Caso de uso para la administración y actuación remota de actuadores IoT multi-inquilino."""

    def __init__(
        self,
        repo_actuadores: RepositorioActuadoresPort,
        repo_organizaciones: RepositorioOrganizacionesPort,
        publicador: PublicadorAlarmaPort,
    ) -> None:
        self._repo_actuadores = repo_actuadores
        self._repo_org = repo_organizaciones
        self._publicador = publicador

    def _to_response_dto(self, entidad: ActuadorIoT) -> ActuadorResponseDTO:
        return ActuadorResponseDTO(
            id=entidad.id,
            planta_id=entidad.planta_id,
            organizacion_id=entidad.organizacion_id,
            nombre=entidad.nombre,
            fabricante=entidad.fabricante,
            modelo=entidad.modelo,
            tuya_device_id=entidad.tuya_device_id,
            local_key=entidad.local_key,
            ip_lan=entidad.ip_lan,
            protocol_version=entidad.protocol_version,
            canal_dp=entidad.canal_dp,
            tipo=entidad.tipo.value if isinstance(entidad.tipo, TipoActuador) else str(entidad.tipo),
            estado=entidad.estado.value if isinstance(entidad.estado, EstadoActuador) else str(entidad.estado),
            alerta_asignada=entidad.alerta_asignada,
            accion_al_disparar=entidad.accion_al_disparar.value
            if isinstance(entidad.accion_al_disparar, AccionDisparo)
            else str(entidad.accion_al_disparar),
            duracion_pulso_segundos=entidad.duracion_pulso_segundos,
            rearme_automatico=entidad.rearme_automatico,
            esta_activo=entidad.esta_activo,
            nodo_unifilar_id=entidad.nodo_unifilar_id,
            ultimo_comando_en=entidad.ultimo_comando_en,
            creado_en=entidad.creado_en,
            actualizado_en=entidad.actualizado_en,
        )

    def crear(self, dto: ActuadorCreateDTO, organizacion_id: str) -> ActuadorResponseDTO:
        planta = self._repo_org.obtener_planta_por_id(dto.planta_id)
        if not planta:
            raise PlantaNoEncontradaError(f"Planta {dto.planta_id} no existe")

        nuevo = ActuadorIoT(
            id=str(uuid.uuid4()),
            planta_id=dto.planta_id,
            organizacion_id=organizacion_id,
            nombre=dto.nombre,
            fabricante=dto.fabricante,
            modelo=dto.modelo,
            tuya_device_id=dto.tuya_device_id,
            local_key=dto.local_key,
            ip_lan=dto.ip_lan,
            protocol_version=dto.protocol_version,
            canal_dp=dto.canal_dp,
            tipo=TipoActuador(dto.tipo) if dto.tipo in TipoActuador._value2member_map_ else TipoActuador.SIRENA_BALIZA,
            estado=EstadoActuador.OFF,
            alerta_asignada=dto.alerta_asignada,
            accion_al_disparar=AccionDisparo(dto.accion_al_disparar)
            if dto.accion_al_disparar in AccionDisparo._value2member_map_
            else AccionDisparo.ACTIVAR,
            duracion_pulso_segundos=dto.duracion_pulso_segundos,
            rearme_automatico=dto.rearme_automatico,
            esta_activo=True,
            nodo_unifilar_id=dto.nodo_unifilar_id,
            ultimo_comando_en=None,
        )

        guardado = self._repo_actuadores.guardar(nuevo)
        return self._to_response_dto(guardado)

    def listar(
        self,
        planta_id: str | None = None,
        organizacion_id: str | None = None,
    ) -> list[ActuadorResponseDTO]:
        if planta_id:
            actuadores = self._repo_actuadores.listar_por_planta(planta_id, solo_activos=False)
        elif organizacion_id and hasattr(self._repo_actuadores, "listar_por_organizacion"):
            repo_org = cast(Any, self._repo_actuadores)
            actuadores = repo_org.listar_por_organizacion(organizacion_id)
        else:
            actuadores = []

        return [self._to_response_dto(a) for a in actuadores]

    def obtener(self, actuador_id: str) -> ActuadorResponseDTO | None:
        actuador = self._repo_actuadores.obtener_por_id(actuador_id)
        if not actuador:
            return None
        return self._to_response_dto(actuador)

    def actualizar(self, actuador_id: str, dto: ActuadorUpdateDTO) -> ActuadorResponseDTO:
        actuador = self._repo_actuadores.obtener_por_id(actuador_id)
        if not actuador:
            raise ValueError(f"Actuador {actuador_id} no encontrado")

        if dto.nombre is not None:
            actuador.nombre = dto.nombre
        if dto.planta_id is not None:
            planta = self._repo_org.obtener_planta_por_id(dto.planta_id)
            if not planta:
                raise PlantaNoEncontradaError(f"Planta {dto.planta_id} no existe")
            actuador.planta_id = dto.planta_id
        if dto.tuya_device_id is not None:
            actuador.tuya_device_id = dto.tuya_device_id
        if dto.local_key is not None:
            actuador.local_key = dto.local_key
        if dto.fabricante is not None:
            actuador.fabricante = dto.fabricante
        if dto.modelo is not None:
            actuador.modelo = dto.modelo
        if dto.ip_lan is not None:
            actuador.ip_lan = dto.ip_lan
        if dto.protocol_version is not None:
            actuador.protocol_version = dto.protocol_version
        if dto.canal_dp is not None:
            actuador.canal_dp = dto.canal_dp
        if dto.tipo is not None:
            actuador.tipo = (
                TipoActuador(dto.tipo) if dto.tipo in TipoActuador._value2member_map_ else TipoActuador.SIRENA_BALIZA
            )
        if dto.alerta_asignada is not None:
            actuador.alerta_asignada = dto.alerta_asignada
        if dto.accion_al_disparar is not None:
            actuador.accion_al_disparar = (
                AccionDisparo(dto.accion_al_disparar)
                if dto.accion_al_disparar in AccionDisparo._value2member_map_
                else AccionDisparo.ACTIVAR
            )
        if dto.duracion_pulso_segundos is not None:
            actuador.duracion_pulso_segundos = dto.duracion_pulso_segundos
        if dto.rearme_automatico is not None:
            actuador.rearme_automatico = dto.rearme_automatico
        if dto.esta_activo is not None:
            actuador.esta_activo = dto.esta_activo
        if dto.nodo_unifilar_id is not None:
            actuador.nodo_unifilar_id = dto.nodo_unifilar_id

        actuador.actualizado_en = datetime.now(timezone.utc)
        actualizado = self._repo_actuadores.guardar(actuador)
        return self._to_response_dto(actualizado)

    def eliminar(self, actuador_id: str) -> bool:
        return self._repo_actuadores.eliminar(actuador_id)

    async def conmutar(self, actuador_id: str, comando: ComandoActuadorDTO) -> bool:
        actuador = self._repo_actuadores.obtener_por_id(actuador_id)
        if not actuador:
            raise ValueError(f"Actuador {actuador_id} no encontrado")

        exito = await self._publicador.publicar_comando_actuador(
            actuador=actuador,
            accion=comando.accion,
            duracion_segundos=comando.duracion_segundos,
        )

        if exito:
            ahora = datetime.now(timezone.utc)
            actuador.ultimo_comando_en = ahora
            accion_norm = comando.accion.strip().upper()
            if accion_norm in ("ACTIVAR", "ON", "ALARMA_SONORA_ON"):
                actuador.estado = EstadoActuador.ON
            elif accion_norm in ("DESACTIVAR", "OFF", "ALARMA_SONORA_OFF"):
                actuador.estado = EstadoActuador.OFF
            self._repo_actuadores.guardar(actuador)

        return exito
