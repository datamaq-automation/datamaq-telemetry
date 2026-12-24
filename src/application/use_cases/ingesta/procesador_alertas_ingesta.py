"""src/application/use_cases/ingesta/procesador_alertas_ingesta.py."""

from datetime import datetime
from typing import Any, ClassVar

import structlog

from src.application.mappers.alerta_mapper import AlertaMapper
from src.application.use_cases.ingesta.tipos_alertas_ingesta import (
    AlertasEvaluadasIngesta,
    ContextoAutoResolucionAlertas,
)
from src.domain.telemetria.entities import (
    AlertaDispositivo,
    Dispositivo,
    LecturaInstantanea,
)
from src.domain.telemetria.ports import (
    LoggerPort,
    NotificadorAlertasPort,
    PublicadorEventosPort,
    RepositorioTelemetriaPort,
)
from src.domain.telemetria.services import (
    AnalizadorCalidadEnergiaService,
    CooldownNotificacionesAlertasService,
    FiltroPersistenciaTemporalService,
)
from src.domain.telemetria.servicios.evaluador_potencia_negativa import FRACCION_MINIMA_DE_S
from src.domain.telemetria.servicios.supresor_rafagas_alertas import SupresorRafagasAlertasService
from src.domain.telemetria.value_objects import SeveridadAlerta

_log = structlog.get_logger(__name__)


def _notificar_alerta_si_corresponde(
    alerta: AlertaDispositivo,
    dispositivo: Dispositivo | None,
    logger: LoggerPort | None = None,
) -> None:
    notif = ProcesadorAlertasIngesta._notificador
    dests = ProcesadorAlertasIngesta._destinatarios
    if alerta.severidad == SeveridadAlerta.CRITICAL and notif and dispositivo and dests:
        cd = ProcesadorAlertasIngesta._cooldown_notificaciones
        if cd.debe_notificar(alerta.dispositivo_id, alerta.tipo_alerta):
            notif.notificar_alerta_critica(alerta, dispositivo, dests)
            cd.registrar_notificacion(alerta.dispositivo_id, alerta.tipo_alerta)
            kwargs = {"device_id": dispositivo.id, "destinatarios_count": len(dests), "tipo_alerta": alerta.tipo_alerta}
            (logger.info if logger else _log.info)("notificacion_alerta_critica_enviada", **kwargs)


def _alerta_abierta_equivalente(
    alerta: AlertaDispositivo, repo_telemetria: RepositorioTelemetriaPort
) -> AlertaDispositivo | None:
    """La más antigua de las abiertas del mismo dispositivo, tipo y fase, si hay alguna."""
    abiertas = repo_telemetria.listar_alertas(dispositivo_id=alerta.dispositivo_id, solo_abiertas=True)
    equivalentes = [a for a in abiertas if a.es_equivalente(alerta)]
    return min(equivalentes, key=lambda a: a.disparada_en) if equivalentes else None


def _despachar_alerta_fn(
    alerta: AlertaDispositivo,
    mac_raw: str,
    repo_telemetria: RepositorioTelemetriaPort,
    publicador: PublicadorEventosPort | None,
    logger: LoggerPort | None,
    dispositivo: Dispositivo | None = None,
) -> None:
    # Si la misma condición ya tiene una alerta abierta, se actualiza esa en vez de abrir otra (#19: un medidor
    # acumulaba 116 SOBRECOMPENSACION_REACTIVA abiertas). Tampoco se vuelve a notificar: es la misma alerta.
    abierta = _alerta_abierta_equivalente(alerta, repo_telemetria)
    if abierta is not None:
        abierta.registrar_reincidencia(alerta)
        repo_telemetria.guardar_alerta(abierta)
        if publicador:
            publicador.publicar_telemetria_en_vivo(
                f"m/wifi/{mac_raw}/alertas",
                AlertaMapper.to_dto(abierta).model_dump(mode="json"),
            )
        if logger:
            logger.info(
                "alerta_reincidente_actualizada",
                dispositivo_id=abierta.dispositivo_id,
                tipo=abierta.tipo_alerta,
                alerta_id=abierta.id,
                ocurrencias=abierta.ocurrencias,
            )
        return
    repo_telemetria.guardar_alerta(alerta)
    if publicador:
        publicador.publicar_telemetria_en_vivo(
            f"m/wifi/{mac_raw}/alertas",
            AlertaMapper.to_dto(alerta).model_dump(mode="json"),
        )
    # #87: flanco + cooldown de 1 h por (dispositivo, tipo). Solo se silencia el log; la alerta ya se persistió/publicó.
    if logger and ProcesadorAlertasIngesta._supresor_rafagas.debe_emitir(
        alerta.dispositivo_id, alerta.tipo_alerta, alerta.severidad, alerta.disparada_en
    ):
        es_critica = alerta.severidad == SeveridadAlerta.CRITICAL
        log_fn = logger.warning if es_critica else logger.info
        log_fn(
            "alerta_calidad_energia_detectada",
            dispositivo_id=alerta.dispositivo_id,
            tipo=alerta.tipo_alerta,
            severidad=alerta.severidad.value,
            mensaje=alerta.mensaje,
            tipo_evento="metrologico",
        )
    _notificar_alerta_si_corresponde(alerta, dispositivo, logger)


def _auto_resolver_alertas_fn(
    dispositivo_id: str,
    mac_raw: str,
    tipos_alerta: list[str],
    recorded_at: datetime,
    repo_telemetria: RepositorioTelemetriaPort,
    publicador: PublicadorEventosPort | None,
    logger: LoggerPort | None,
) -> None:
    alertas_abiertas = repo_telemetria.listar_alertas(
        dispositivo_id=dispositivo_id,
        solo_abiertas=True,
    )
    for a in alertas_abiertas:
        if a.tipo_alerta in tipos_alerta:
            a.marcar_resuelta(
                recorded_at,
                observaciones="Despeje automático: la variable normalizó su valor dentro del rango admisible.",
            )
            repo_telemetria.guardar_alerta(a)
            ProcesadorAlertasIngesta._cooldown_notificaciones.resetear(dispositivo_id, a.tipo_alerta)
            if publicador:
                publicador.publicar_telemetria_en_vivo(
                    f"m/wifi/{mac_raw}/alertas",
                    AlertaMapper.to_dto(a).model_dump(mode="json"),
                )
            if logger:
                logger.info(
                    "alerta_auto_resuelta_normalizada",
                    dispositivo_id=dispositivo_id,
                    tipo=a.tipo_alerta,
                    duracion_segundos=a.duracion_segundos,
                )


def _evaluar_tension_fn(
    dispositivo: Dispositivo,
    mac_raw: str,
    lectura: LecturaInstantanea,
    recorded_at: datetime,
    repo: RepositorioTelemetriaPort,
    pub: PublicadorEventosPort | None,
    log: LoggerPort | None,
) -> AlertaDispositivo | None:
    alerta_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_tension(dispositivo.id, lectura)
    alerta = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
        dispositivo.id, alerta_raw, categoria="TENSION", ahora=recorded_at
    )
    if alerta:
        _despachar_alerta_fn(alerta, mac_raw, repo, pub, log, dispositivo)
    return alerta_raw


def _evaluar_desbalance_fn(
    dispositivo: Dispositivo,
    mac_raw: str,
    lectura: LecturaInstantanea,
    es_monofasico: bool,
    recorded_at: datetime,
    repo: RepositorioTelemetriaPort,
    pub: PublicadorEventosPort | None,
    log: LoggerPort | None,
) -> tuple[AlertaDispositivo | None, AlertaDispositivo | None]:
    alerta_v_raw = (
        AnalizadorCalidadEnergiaService.evaluar_alerta_desbalance(dispositivo.id, lectura)
        if not es_monofasico
        else None
    )
    alerta_v = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
        dispositivo.id, alerta_v_raw, categoria="DESBALANCE_TENSION", ahora=recorded_at
    )
    if alerta_v:
        _despachar_alerta_fn(alerta_v, mac_raw, repo, pub, log, dispositivo)

    alerta_i_raw = (
        AnalizadorCalidadEnergiaService.evaluar_alerta_desbalance_corriente(
            dispositivo.id, lectura, es_monofasico=es_monofasico
        )
        if not es_monofasico
        else None
    )
    alerta_i = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
        dispositivo.id, alerta_i_raw, categoria="DESBALANCE_CORRIENTE", ahora=recorded_at
    )
    if alerta_i:
        _despachar_alerta_fn(alerta_i, mac_raw, repo, pub, log, dispositivo)

    return alerta_v_raw, alerta_i_raw


def _evaluar_ti_fn(
    dispositivo: Dispositivo,
    mac_raw: str,
    lectura: LecturaInstantanea,
    recorded_at: datetime,
    repo: RepositorioTelemetriaPort,
    pub: PublicadorEventosPort | None,
    log: LoggerPort | None,
) -> tuple[list[AlertaDispositivo], list[AlertaDispositivo], list[AlertaDispositivo], list[AlertaDispositivo]]:
    tipo_inst = getattr(dispositivo, "tipo_instalacion", "CONSUMO")
    fases_ti_list = [f.strip().upper() for f in getattr(dispositivo, "fases_con_ti", "R,S,T").split(",")]
    alertas_ti_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_ti_invertido(
        fraccion_minima_s=ProcesadorAlertasIngesta.fraccion_minima_s,
        dispositivo_id=dispositivo.id,
        lectura=lectura,
        tipo_instalacion=tipo_inst,
        fases_con_ti=fases_ti_list,
    )
    for a_ti in alertas_ti_raw:
        a_filtrada = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
            dispositivo.id, a_ti, categoria=f"TI_INVERTIDO_{a_ti.mensaje[:50]}", ahora=recorded_at
        )
        if a_filtrada:
            _despachar_alerta_fn(a_filtrada, mac_raw, repo, pub, log, dispositivo)

    alertas_cruce_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_cruce_ti(
        dispositivo_id=dispositivo.id,
        lectura=lectura,
        tipo_instalacion=tipo_inst,
        fases_con_ti=fases_ti_list,
    )
    for a_cruce in alertas_cruce_raw:
        a_filtrada = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
            dispositivo.id, a_cruce, categoria=f"CRUCE_TI_{a_cruce.mensaje[:50]}", ahora=recorded_at
        )
        if a_filtrada:
            _despachar_alerta_fn(a_filtrada, mac_raw, repo, pub, log, dispositivo)

    alertas_misma_fase_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_tis_en_misma_fase(
        dispositivo_id=dispositivo.id,
        lectura=lectura,
        tipo_instalacion=tipo_inst,
        fases_con_ti=fases_ti_list,
    )
    for a_mf in alertas_misma_fase_raw:
        a_filtrada = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
            dispositivo.id, a_mf, categoria=f"TI_MISMA_FASE_{a_mf.mensaje[:50]}", ahora=recorded_at
        )
        if a_filtrada:
            _despachar_alerta_fn(a_filtrada, mac_raw, repo, pub, log, dispositivo)

    alertas_desconectado_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_ti_desconectado(
        dispositivo_id=dispositivo.id,
        lectura=lectura,
        fases_con_ti=fases_ti_list,
    )
    for a_desc in alertas_desconectado_raw:
        a_filtrada = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
            dispositivo.id, a_desc, categoria=f"TI_DESCONECTADO_{a_desc.mensaje[:50]}", ahora=recorded_at
        )
        if a_filtrada:
            _despachar_alerta_fn(a_filtrada, mac_raw, repo, pub, log, dispositivo)

    return alertas_ti_raw, alertas_cruce_raw, alertas_misma_fase_raw, alertas_desconectado_raw


def _evaluar_fp_fn(
    dispositivo: Dispositivo,
    mac_raw: str,
    lectura: LecturaInstantanea,
    recorded_at: datetime,
    repo: RepositorioTelemetriaPort,
    pub: PublicadorEventosPort | None,
    log: LoggerPort | None,
    hay_anomalia_ti: bool = False,
) -> tuple[AlertaDispositivo | None, AlertaDispositivo | None]:
    if hay_anomalia_ti:
        return None, None

    alerta_fp_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_factor_potencia(dispositivo.id, lectura)
    alerta_fp = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
        dispositivo.id, alerta_fp_raw, categoria="BAJO_FACTOR_POTENCIA", ahora=recorded_at
    )
    if alerta_fp:
        _despachar_alerta_fn(alerta_fp, mac_raw, repo, pub, log, dispositivo)

    alerta_sc_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_sobrecompensacion_reactiva(dispositivo.id, lectura)
    alerta_sc = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
        dispositivo.id, alerta_sc_raw, categoria="SOBRECOMPENSACION_REACTIVA", ahora=recorded_at
    )
    if alerta_sc:
        _despachar_alerta_fn(alerta_sc, mac_raw, repo, pub, log, dispositivo)

    return alerta_fp_raw, alerta_sc_raw


def _evaluar_thd_fn(
    dispositivo: Dispositivo,
    mac_raw: str,
    lectura: LecturaInstantanea,
    recorded_at: datetime,
    repo: RepositorioTelemetriaPort,
    pub: PublicadorEventosPort | None,
    log: LoggerPort | None,
) -> list[AlertaDispositivo]:
    alertas_raw = AnalizadorCalidadEnergiaService.evaluar_alertas_distorsion_armonica(dispositivo.id, lectura)
    for a in alertas_raw:
        a_filtrada = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
            dispositivo.id,
            a,
            categoria=f"THD_{a.tipo_alerta}_{a.fase or 'GLOBAL'}",
            ahora=recorded_at,
        )
        if a_filtrada:
            _despachar_alerta_fn(a_filtrada, mac_raw, repo, pub, log, dispositivo)
    return alertas_raw


def _evaluar_potencia_negativa_fn(
    dispositivo: Dispositivo,
    mac_raw: str,
    lectura: LecturaInstantanea,
    recorded_at: datetime,
    repo: RepositorioTelemetriaPort,
    pub: PublicadorEventosPort | None,
    log: LoggerPort | None,
) -> AlertaDispositivo | None:
    tipo_inst = getattr(dispositivo, "tipo_instalacion", "CONSUMO")
    alerta_raw = AnalizadorCalidadEnergiaService.evaluar_alerta_potencia_negativa(
        dispositivo_id=dispositivo.id,
        lectura=lectura,
        tipo_instalacion=tipo_inst,
        umbral_p_minima_w=-100.0,
        fraccion_minima_s=ProcesadorAlertasIngesta.fraccion_minima_s,
    )
    alerta = ProcesadorAlertasIngesta._filtro_persistencia.procesar_alerta(
        dispositivo.id, alerta_raw, categoria="POTENCIA_NEGATIVA", ahora=recorded_at
    )
    if alerta:
        _despachar_alerta_fn(alerta, mac_raw, repo, pub, log, dispositivo)
    return alerta_raw


class ProcesadorAlertasIngesta:
    """Orquesta la evaluación, persistencia temporal y auto-resolución de alertas normativas."""

    _filtro_persistencia: ClassVar[FiltroPersistenciaTemporalService] = FiltroPersistenciaTemporalService()
    _cooldown_notificaciones: ClassVar[CooldownNotificacionesAlertasService] = CooldownNotificacionesAlertasService()
    _supresor_rafagas: ClassVar[SupresorRafagasAlertasService] = SupresorRafagasAlertasService()
    _notificador: ClassVar[NotificadorAlertasPort | None] = None
    _destinatarios: ClassVar[list[str]] = []
    fraccion_minima_s: ClassVar[float] = FRACCION_MINIMA_DE_S

    _evaluar_tension = staticmethod(_evaluar_tension_fn)
    _evaluar_desbalance = staticmethod(_evaluar_desbalance_fn)
    _evaluar_ti = staticmethod(_evaluar_ti_fn)
    _evaluar_fp = staticmethod(_evaluar_fp_fn)
    _evaluar_thd = staticmethod(_evaluar_thd_fn)
    _evaluar_potencia_negativa = staticmethod(_evaluar_potencia_negativa_fn)

    @classmethod
    def configurar_notificador(
        cls,
        notificador: NotificadorAlertasPort | None,
        destinatarios: list[str] | None = None,
    ) -> None:
        cls._notificador = notificador
        cls._destinatarios = destinatarios or []

    @classmethod
    def limpiar_estado(cls) -> None:
        """Vacía el estado de persistencia y cooldown en memoria (útil para pruebas)."""
        cls._filtro_persistencia.limpiar()
        cls._cooldown_notificaciones.limpiar()
        cls._supresor_rafagas.limpiar()

    @classmethod
    def _auto_resolver_todas_normalizadas(
        cls,
        ctx: ContextoAutoResolucionAlertas,
        alertas: AlertasEvaluadasIngesta,
        hay_anomalia_ti: bool = False,
    ) -> None:
        dispositivo_id, mac_raw, recorded_at = ctx.dispositivo_id, ctx.mac_raw, ctx.recorded_at
        repo, pub, log = ctx.repo, ctx.pub, ctx.log
        tension_raw, desbalance_raw, ti_raw = alertas.tension, alertas.desbalance, alertas.ti
        fp_raw, thd_raw, potencia_neg_raw = alertas.fp, alertas.thd, alertas.potencia_neg
        if tension_raw is None:
            cls._auto_resolver_alertas(
                dispositivo_id, mac_raw, ["BAJA_TENSION", "SOBRETENSION", "FALTA_FASE"], recorded_at, repo, pub, log
            )
        desb_v, desb_i = desbalance_raw
        if desb_v is None:
            cls._auto_resolver_alertas(dispositivo_id, mac_raw, ["DESBALANCE_TENSION"], recorded_at, repo, pub, log)
        if desb_i is None:
            cls._auto_resolver_alertas(
                dispositivo_id,
                mac_raw,
                ["DESBALANCE_CORRIENTE", "DESBALANCE_CORRIENTE_CRITICAL"],
                recorded_at,
                repo,
                pub,
                log,
            )
        ti_inv, ti_cruce, ti_misma_fase, ti_desconectado = ti_raw
        if not ti_inv:
            cls._auto_resolver_alertas(dispositivo_id, mac_raw, ["TI_INVERTIDO"], recorded_at, repo, pub, log)
        if not ti_cruce:
            cls._auto_resolver_alertas(dispositivo_id, mac_raw, ["CRUCE_TI_FASE"], recorded_at, repo, pub, log)
        if not ti_misma_fase:
            cls._auto_resolver_alertas(dispositivo_id, mac_raw, ["TIS_EN_MISMA_FASE"], recorded_at, repo, pub, log)
        if not ti_desconectado:
            cls._auto_resolver_alertas(dispositivo_id, mac_raw, ["TI_DESCONECTADO"], recorded_at, repo, pub, log)
        anomalia_ti_presente = hay_anomalia_ti or bool(ti_cruce or ti_misma_fase)
        fp_bajo, fp_sobrecomp = fp_raw
        if not anomalia_ti_presente:
            if fp_bajo is None:
                cls._auto_resolver_alertas(
                    dispositivo_id, mac_raw, ["BAJO_FACTOR_POTENCIA"], recorded_at, repo, pub, log
                )
            if fp_sobrecomp is None:
                cls._auto_resolver_alertas(
                    dispositivo_id, mac_raw, ["SOBRECOMPENSACION_REACTIVA"], recorded_at, repo, pub, log
                )
        if not thd_raw:
            alertas_thd = [
                "ALTO_THD_TENSION_WARNING",
                "ALTO_THD_TENSION_CRITICAL",
                "ALTO_THD_CORRIENTE",
                "RIESGO_RESONANCIA_CAPACITORES",
            ]
            cls._auto_resolver_alertas(dispositivo_id, mac_raw, alertas_thd, recorded_at, repo, pub, log)
        if potencia_neg_raw is None:
            cls._auto_resolver_alertas(dispositivo_id, mac_raw, ["POTENCIA_NEGATIVA"], recorded_at, repo, pub, log)

    @classmethod
    def procesar_alertas(
        cls,
        dispositivo: Dispositivo,
        mac_raw: str,
        lectura: LecturaInstantanea,
        recorded_at: datetime,
        repo_telemetria: RepositorioTelemetriaPort,
        publicador: PublicadorEventosPort | None = None,
        logger: LoggerPort | None = None,
    ) -> None:
        tipo_instalacion = getattr(dispositivo, "tipo_instalacion", "CONSUMO")
        fases_con_ti_raw = getattr(dispositivo, "fases_con_ti", "R,S,T")
        es_monofasico = AnalizadorCalidadEnergiaService.es_instalacion_monofasica(tipo_instalacion, fases_con_ti_raw)

        t_raw = cls._evaluar_tension(dispositivo, mac_raw, lectura, recorded_at, repo_telemetria, publicador, logger)
        d_raw = cls._evaluar_desbalance(
            dispositivo, mac_raw, lectura, es_monofasico, recorded_at, repo_telemetria, publicador, logger
        )
        ti_raw = cls._evaluar_ti(dispositivo, mac_raw, lectura, recorded_at, repo_telemetria, publicador, logger)
        hay_anomalia_ti = bool(ti_raw[1] or ti_raw[2])  # ti_cruce o ti_misma_fase
        fp_raw = cls._evaluar_fp(
            dispositivo,
            mac_raw,
            lectura,
            recorded_at,
            repo_telemetria,
            publicador,
            logger,
            hay_anomalia_ti=hay_anomalia_ti,
        )
        thd_raw = cls._evaluar_thd(dispositivo, mac_raw, lectura, recorded_at, repo_telemetria, publicador, logger)
        potencia_neg_raw = cls._evaluar_potencia_negativa(
            dispositivo, mac_raw, lectura, recorded_at, repo_telemetria, publicador, logger
        )

        cls._auto_resolver_todas_normalizadas(
            ContextoAutoResolucionAlertas(
                dispositivo_id=dispositivo.id,
                mac_raw=mac_raw,
                recorded_at=recorded_at,
                repo=repo_telemetria,
                pub=publicador,
                log=logger,
            ),
            AlertasEvaluadasIngesta(
                tension=t_raw,
                desbalance=d_raw,
                ti=ti_raw,
                fp=fp_raw,
                thd=thd_raw,
                potencia_neg=potencia_neg_raw,
            ),
            hay_anomalia_ti=hay_anomalia_ti,
        )

        cls._auto_resolver_alertas(
            dispositivo.id,
            mac_raw,
            # PÉRDIDA_COMUNICACIÓN la cierra el monitor, por hora de recepción: acá la hora es la del dato, que
            # en un reenvío puede ser de hace horas (#323).
            ["CONECTIVIDAD_INESTABLE"],
            recorded_at,
            repo_telemetria,
            publicador,
            logger,
        )

    @classmethod
    def evaluar_conectividad(
        cls,
        dispositivo: Dispositivo,
        mac_raw: str,
        payload: dict[str, Any],
        recorded_at: datetime,
        repo_telemetria: RepositorioTelemetriaPort,
        publicador: PublicadorEventosPort | None = None,
        logger: LoggerPort | None = None,
    ) -> None:
        wifi = payload.get("wifi")
        if isinstance(wifi, dict):
            rssi = wifi.get("rssi")
            quality = wifi.get("quality")
            if (rssi is not None and isinstance(rssi, (int, float)) and rssi < -78) or (
                quality is not None and isinstance(quality, (int, float)) and quality < 40
            ):
                alerta = AlertaDispositivo(
                    id=None,
                    dispositivo_id=dispositivo.id,
                    tipo_alerta="CONECTIVIDAD_INESTABLE",
                    severidad=SeveridadAlerta.WARNING,
                    categoria="CONECTIVIDAD",
                    mensaje=f"Señal Wi-Fi de calidad degradada (RSSI: {rssi} dBm, Calidad: {quality}%).",
                    disparada_en=recorded_at,
                )
                cls._despachar_alerta(alerta, mac_raw, repo_telemetria, publicador, logger, dispositivo)
            else:
                cls._auto_resolver_alertas(
                    dispositivo.id,
                    mac_raw,
                    ["CONECTIVIDAD_INESTABLE"],
                    recorded_at,
                    repo_telemetria,
                    publicador,
                    logger,
                )

    _despachar_alerta = staticmethod(_despachar_alerta_fn)
    _auto_resolver_alertas = staticmethod(_auto_resolver_alertas_fn)
