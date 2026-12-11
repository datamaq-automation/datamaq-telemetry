"""src/application/use_cases/gestionar_puesta_en_servicio.py — Casos de uso SGC ISO 9001 (#337)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from src.application.dtos.sgc_dto import (
    AvanzarEstadoSgcRequestDTO,
    CrearPuestaEnServicioRequestDTO,
    MedicionFaseSgcDTO,
    NoConformidadSgcDTO,
    PuestaEnServicioResponseDTO,
    RegistrarCalibracionTIRequestDTO,
    ValidarLecturaSgcRequestDTO,
)
from src.domain.sgc.acta_homologacion import (
    ActaHomologacionCertificada,
    GeneradorActaHomologacionService,
)
from src.domain.sgc.calibracion_ti import ChecklistVerificacionSgc, ParametrosCalibracionTI
from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.exceptions import PuestaEnServicioInvalidaError
from src.domain.sgc.ports import RepositorioPuestasEnServicioPort
from src.domain.sgc.validador_metrologico import (
    ReporteValidacionMetrologica,
    ValidadorMetrologicoService,
)
from src.domain.sgc.value_objects import EstadoPuestaEnServicio, OrdenTrabajoSgc
from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.value_objects import (
    Corriente,
    FactorPotencia,
    PotenciaActiva,
    PotenciaReactiva,
    Tension,
)


def _a_response_dto(puesta: PuestaEnServicio, sha256_acta: str | None) -> PuestaEnServicioResponseDTO:
    return PuestaEnServicioResponseDTO(
        puesta_id=puesta.puesta_id,
        orden_trabajo_id=puesta.orden_trabajo.orden_trabajo_id,
        planta_id=puesta.orden_trabajo.planta_id,
        dispositivo_id=puesta.orden_trabajo.dispositivo_id,
        responsable=puesta.orden_trabajo.responsable,
        estado=puesta.estado.value,
        no_conformidades=[
            NoConformidadSgcDTO(
                codigo=nc.codigo,
                descripcion=nc.descripcion,
                sugerencia_correctiva=nc.sugerencia_correctiva,
                severidad=nc.severidad.value,
                fase_afectada=nc.fase_afectada,
                resuelta=nc.resuelta,
                observacion_resolucion=nc.observacion_resolucion,
            )
            for nc in puesta.no_conformidades
        ],
        calibracion_ti=puesta.calibracion_ti.a_dict_trazabilidad() if puesta.calibracion_ti else None,
        checklist_completo=puesta.checklist.esta_completo_obligatorios if puesta.checklist else True,
        sha256_acta=sha256_acta,
    )


def _a_medicion_fase(dto: MedicionFaseSgcDTO) -> MedicionFase:
    return MedicionFase(
        tension=Tension(dto.tension_v),
        corriente=Corriente(dto.corriente_a),
        potencia_activa=PotenciaActiva(dto.potencia_activa_w),
        potencia_reactiva=PotenciaReactiva(dto.potencia_reactiva_var),
        factor_potencia=FactorPotencia(dto.factor_potencia),
        thd_i_porcentaje=dto.thd_i_pct,
    )


class GestionarPuestaEnServicioUseCase:
    """Orquesta el ciclo de vida SGC de puestas en servicio sobre el repositorio."""

    def __init__(self, repositorio: RepositorioPuestasEnServicioPort) -> None:
        self.repositorio = repositorio

    def crear(self, planta_id: str, dto: CrearPuestaEnServicioRequestDTO) -> PuestaEnServicioResponseDTO:
        ahora = datetime.now(timezone.utc)
        orden = OrdenTrabajoSgc(
            orden_trabajo_id=dto.orden_trabajo_id,
            planta_id=planta_id,
            dispositivo_id=dto.dispositivo_id,
            responsable=dto.responsable,
            fecha_programada=dto.fecha_programada,
        )
        puesta = PuestaEnServicio(
            puesta_id=str(uuid.uuid4()),
            orden_trabajo=orden,
            checklist=ChecklistVerificacionSgc.checklist_base_ti(),
            creada_en=ahora,
            actualizada_en=ahora,
        )
        guardada = self.repositorio.guardar(puesta)
        return _a_response_dto(guardada, None)

    def obtener(self, puesta_id: str) -> PuestaEnServicioResponseDTO | None:
        encontrado = self.repositorio.obtener(puesta_id)
        if encontrado is None:
            return None
        puesta, sha256 = encontrado
        return _a_response_dto(puesta, sha256)

    def listar_por_planta(self, planta_id: str) -> list[PuestaEnServicioResponseDTO]:
        return [_a_response_dto(p, sha) for p, sha in self.repositorio.listar_por_planta(planta_id)]

    def avanzar_estado(
        self, puesta_id: str, dto: AvanzarEstadoSgcRequestDTO, actor: str
    ) -> PuestaEnServicioResponseDTO:
        puesta, sha = self._obtener_o_fallar(puesta_id)
        actualizada = puesta.avanzar_a(EstadoPuestaEnServicio(dto.estado_destino), actor=actor, motivo=dto.motivo)
        if actualizada.estado == EstadoPuestaEnServicio.HOMOLOGADA:
            acta = GeneradorActaHomologacionService.generar_acta(actualizada)
            sha = acta.sha256_acta
        guardada = self.repositorio.guardar(actualizada, sha256_acta=sha)
        return _a_response_dto(guardada, sha)

    def registrar_calibracion_ti(
        self, puesta_id: str, dto: RegistrarCalibracionTIRequestDTO, actor: str
    ) -> PuestaEnServicioResponseDTO:
        puesta, sha = self._obtener_o_fallar(puesta_id)
        cal = ParametrosCalibracionTI(
            ct_ratio=dto.ct_ratio,
            operador_responsable=dto.operador_responsable,
            ct_fases_invertidas=tuple(dto.ct_fases_invertidas),
            offsets_angulares_grados=tuple(dto.offsets_angulares_grados.items()),
            orden_fases=dto.orden_fases,
            numeros_serie_sensores=tuple(dto.numeros_serie_sensores.items()),
            fotos_placa_refs=tuple(dto.fotos_placa_refs),
        )
        actualizada, _ = puesta.registrar_calibracion_ti(
            cal, actor=actor, motivo=dto.motivo, orden_cambio_id=dto.orden_cambio_id
        )
        guardada = self.repositorio.guardar(actualizada, sha256_acta=sha)
        return _a_response_dto(guardada, sha)

    def validar_metrologia(
        self, puesta_id: str, dto: ValidarLecturaSgcRequestDTO
    ) -> tuple[PuestaEnServicioResponseDTO, ReporteValidacionMetrologica]:
        puesta, sha = self._obtener_o_fallar(puesta_id)
        lectura = LecturaInstantanea(
            id=None,
            dispositivo_id=puesta.orden_trabajo.dispositivo_id,
            registrado_en=datetime.now(timezone.utc),
            fase_r=_a_medicion_fase(dto.fase_r),
            fase_s=_a_medicion_fase(dto.fase_s),
            fase_t=_a_medicion_fase(dto.fase_t),
        )
        reporte = ValidadorMetrologicoService.validar_lectura(
            lectura,
            tiene_generacion_solar=dto.tiene_generacion_solar,
            carga_resistiva=dto.carga_resistiva,
            fases_con_ti=dto.fases_con_ti,
        )
        actualizada = puesta
        for nc in reporte.no_conformidades:
            actualizada = actualizada.registrar_no_conformidad(nc)
        guardada = self.repositorio.guardar(actualizada, sha256_acta=sha)
        return _a_response_dto(guardada, sha), reporte

    def emitir_acta(self, puesta_id: str) -> ActaHomologacionCertificada:
        puesta, _ = self._obtener_o_fallar(puesta_id)
        acta = GeneradorActaHomologacionService.generar_acta(puesta)
        self.repositorio.guardar(puesta, sha256_acta=acta.sha256_acta)
        return acta

    def _obtener_o_fallar(self, puesta_id: str) -> tuple[PuestaEnServicio, str | None]:
        encontrado = self.repositorio.obtener(puesta_id)
        if encontrado is None:
            raise PuestaEnServicioInvalidaError(f"Puesta en servicio '{puesta_id}' no encontrada.")
        return encontrado
