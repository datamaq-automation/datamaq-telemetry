"""src/application/use_cases/gestionar_cargas.py."""

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from src.application.dtos.carga_dto import (
    CargaCreateDTO,
    CargaResponseDTO,
    CargaUpdateDTO,
    ConfirmarFirmaRequestDTO,
    FirmaManualRequestDTO,
)
from src.application.mappers.carga_mapper import CargaMapper
from src.domain.cargas.entities import Carga
from src.domain.cargas.exceptions import (
    CanalAutomateYaAsignadoError,
    CargaDuplicadaError,
    CargaNoEncontradaError,
    FirmaCargaInvalidaError,
    FirmaNoConfirmableError,
)
from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.cargas.value_objects import FirmaCarga, OrigenFirma


@dataclass(frozen=True)
class ResultadoConfirmacionFirma:
    """`transicion` es True solo cuando la firma pasó de INFERIDA a CONFIRMADA en esta llamada."""

    carga: CargaResponseDTO
    transicion: bool


class GestionarCargasUseCase:
    """CRUD del catálogo de cargas detrás de un medidor agregado.

    Es la puerta de entrada del conocimiento del proceso: qué hay conectado. El doc
    conceptual de disponibilidad (§6.3) insiste en que ese conocimiento se *inyecta*
    como restricción de diseño y no se espera que la estadística lo descubra sola —
    este catálogo es esa inyección.
    """

    def __init__(self, repo_cargas: RepositorioCargasPort) -> None:
        self.repo_cargas = repo_cargas

    def _obtener_o_fallar(self, carga_id: str) -> Carga:
        carga = self.repo_cargas.obtener_por_id(carga_id)
        if not carga:
            raise CargaNoEncontradaError(f"Carga '{carga_id}' no encontrada.")
        return carga

    def listar_cargas(self, dispositivo_id: str | None = None, solo_activas: bool = False) -> list[CargaResponseDTO]:
        if dispositivo_id is None:
            cargas = self.repo_cargas.listar()
            if solo_activas:
                cargas = [c for c in cargas if c.activa]
        else:
            cargas = self.repo_cargas.listar_por_dispositivo(dispositivo_id, solo_activas=solo_activas)
        return [CargaMapper.to_dto(c) for c in cargas]

    def obtener_carga(self, carga_id: str) -> CargaResponseDTO:
        return CargaMapper.to_dto(self._obtener_o_fallar(carga_id))

    def registrar_carga(self, dto: CargaCreateDTO) -> CargaResponseDTO:
        existente = self.repo_cargas.obtener_por_nombre(dto.dispositivo_id, dto.nombre)
        if existente:
            raise CargaDuplicadaError(
                f"El dispositivo '{dto.dispositivo_id}' ya tiene una carga llamada '{dto.nombre}'."
            )
        entity = CargaMapper.create_dto_to_entity(dto, str(uuid.uuid4()))
        return CargaMapper.to_dto(self.repo_cargas.guardar(entity))

    def actualizar_carga(self, carga_id: str, dto: CargaUpdateDTO) -> CargaResponseDTO:
        carga = self._obtener_o_fallar(carga_id)

        if dto.nombre is not None and dto.nombre != carga.nombre:
            colision = self.repo_cargas.obtener_por_nombre(carga.dispositivo_id, dto.nombre)
            if colision is not None and colision.id != carga.id:
                raise CargaDuplicadaError(
                    f"El dispositivo '{carga.dispositivo_id}' ya tiene una carga llamada '{dto.nombre}'."
                )
            carga.nombre = dto.nombre
        if dto.categoria is not None:
            carga.categoria = dto.categoria
        if dto.naturaleza_electrica is not None:
            carga.naturaleza_electrica = dto.naturaleza_electrica
        if dto.patron_operacion is not None:
            carga.patron_operacion = dto.patron_operacion
        if dto.potencia_nominal_w is not None:
            carga.potencia_nominal_w = dto.potencia_nominal_w
        if dto.activa is not None:
            carga.activa = dto.activa
        self._aplicar_conexion_automate(carga, dto)

        return CargaMapper.to_dto(self.repo_cargas.guardar(carga))

    def _aplicar_conexion_automate(self, carga: Carga, dto: CargaUpdateDTO) -> None:
        """Aplica la ubicación y el canal del autómata (issue #289) y rechaza un canal que ya usa otra carga."""
        if dto.nodo_alimentacion_id is not None:
            carga.nodo_alimentacion_id = dto.nodo_alimentacion_id
        if dto.automate_device_id is not None:
            carga.automate_device_id = dto.automate_device_id
        if dto.canal_entrada is not None:
            carga.canal_entrada = dto.canal_entrada
        if dto.nivel_activo is not None:
            carga.nivel_activo = dto.nivel_activo
        if dto.tipo_proceso is not None:
            carga.tipo_proceso = dto.tipo_proceso
        if dto.forma_arranque is not None:
            carga.forma_arranque = dto.forma_arranque
        carga.validar_conexion_automate()
        if carga.canal_entrada is None or carga.automate_device_id is None:
            return
        ocupante = self.repo_cargas.obtener_por_canal_automate(carga.automate_device_id, carga.canal_entrada)
        if ocupante is not None and ocupante.id != carga.id:
            raise CanalAutomateYaAsignadoError(
                f"El canal {carga.canal_entrada} del autómata ya lo usa la carga '{ocupante.nombre}'."
            )

    def fijar_firma_manual(self, carga_id: str, dto: FirmaManualRequestDTO) -> CargaResponseDTO:
        """Calibración manual, el escape para cuando no hay campaña posible.

        La firma queda marcada `CHAPA` a propósito: no fue medida sobre el equipo, así
        que el motor de atribución debe confiar menos en ella que en una de campaña.
        """
        carga = self._obtener_o_fallar(carga_id)
        if dto.dispersion_w > dto.potencia_w:
            raise FirmaCargaInvalidaError(
                "La dispersión no puede superar a la potencia: describiría una carga que apaga y prende sola."
            )

        carga.firma = FirmaCarga(
            potencia_w=dto.potencia_w,
            dispersion_w=dto.dispersion_w,
            potencia_reactiva_var=dto.potencia_reactiva_var,
            factor_potencia=dto.factor_potencia,
            duracion_encendido_s=dto.duracion_encendido_s,
            duracion_apagado_s=dto.duracion_apagado_s,
            origen=OrigenFirma.CHAPA,
            muestras=0,
            medida_en=datetime.now(timezone.utc),
        )
        return CargaMapper.to_dto(self.repo_cargas.guardar(carga))

    def confirmar_firma(self, carga_id: str, dto: ConfirmarFirmaRequestDTO) -> ResultadoConfirmacionFirma:
        """Pasa la firma de INFERIDA a CONFIRMADA: la confirma un operador, no el motor.

        Al confirmar, la carga queda activa: las propuestas por inferencia nacen inactivas y el emparejador solo usa las
        activas (#602). Solo se transiciona desde INFERIDA. Si ya está CONFIRMADA, es idempotente: devuelve la
        carga tal cual, sin aplicar los ajustes del body. CHAPA, CAMPANA o una carga sin firma no
        se confirman (409). Los ajustes respetan la regla de la firma: la dispersión no puede
        superar a la potencia.
        """
        carga = self._obtener_o_fallar(carga_id)
        firma = carga.firma
        if firma is None:
            raise FirmaNoConfirmableError(f"La carga '{carga_id}' no tiene firma: no hay nada que confirmar.")
        if firma.origen == OrigenFirma.CONFIRMADA:
            return ResultadoConfirmacionFirma(carga=CargaMapper.to_dto(carga), transicion=False)
        if firma.origen != OrigenFirma.INFERIDA:
            raise FirmaNoConfirmableError(
                f"La firma de '{carga_id}' tiene origen {firma.origen.value}: solo se confirma una firma INFERIDA."
            )

        potencia_w = dto.potencia_nominal_kw * 1000.0 if dto.potencia_nominal_kw is not None else firma.potencia_w
        dispersion_w = dto.tolerancia_kw * 1000.0 if dto.tolerancia_kw is not None else firma.dispersion_w
        if dispersion_w > potencia_w:
            raise FirmaCargaInvalidaError(
                "La dispersión no puede superar a la potencia: describiría una carga que apaga y prende sola."
            )

        carga.firma = replace(firma, potencia_w=potencia_w, dispersion_w=dispersion_w, origen=OrigenFirma.CONFIRMADA)
        carga.activa = True
        guardada = self.repo_cargas.guardar(carga)
        return ResultadoConfirmacionFirma(carga=CargaMapper.to_dto(guardada), transicion=True)
