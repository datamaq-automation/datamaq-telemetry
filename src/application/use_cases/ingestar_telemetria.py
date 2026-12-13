"""src/application/use_cases/ingestar_telemetria.py."""

import math
import threading
from datetime import datetime, timezone
from typing import Any, ClassVar

from src.application.mappers.payload_telemetria_parser import (
    TelemetriaPayloadParser,
    acotar_payload_bruto,
    parse_fase,
    parse_timestamp,
    sanear_entero,
    sanear_ip,
)
from src.application.mappers.telemetria_mapper import TelemetriaMapper
from src.application.services.energia_potencia_corregida import (
    configurar_integrador_compartido,
    integrador_compartido,
)
from src.application.services.monitor_lag_telemetria import (
    UMBRAL_LAG_ADVERTENCIA_SEGUNDOS,
    get_monitor_lag_telemetria,
)
from src.application.services.repositorio_configuracion_dispositivo import RepositorioConfiguracionDispositivo
from src.application.use_cases.gestionar_disponibilidad import (
    GestionarDisponibilidadUseCase,
)
from src.application.use_cases.ingesta.capturador_campana import (
    CapturadorCampanaIngesta,
)
from src.application.use_cases.ingesta.procesador_alertas_ingesta import (
    ProcesadorAlertasIngesta,
)
from src.application.use_cases.ingesta.procesador_lecturas_instantaneas import (
    ProcesadorLecturasInstantaneas,
)
from src.application.use_cases.ingesta.resolvedor_dispositivo import (
    ResolvedorDispositivoIngesta,
)
from src.application.use_cases.ingestar_harmonics_thd import IngestarHarmonicsThdUseCase
from src.domain.telemetria.entities import Dispositivo, MedicionFase
from src.domain.telemetria.ports import (
    LoggerPort,
    PublicadorEventosPort,
    RepositorioDispositivosPort,
    RepositorioTelemetriaPort,
)
from src.domain.telemetria.servicios.analizador_calidad_metrologica import AnalizadorMetrologicoService


def _calcular_error_fasorial_fase(lectura: Any, fase: str) -> float | None:
    """Calcula el porcentaje de error fasorial para una fase individual (IEEE 1459)."""
    fase_obj = getattr(lectura, f"fase_{fase}", None)

    p = getattr(fase_obj, "potencia_activa", None) if fase_obj else None
    q = getattr(fase_obj, "potencia_reactiva", None) if fase_obj else None
    s = getattr(fase_obj, "potencia_aparente", None) if fase_obj else None
    thd = None
    if fase_obj is not None:
        thd = getattr(fase_obj, "thd_i_porcentaje", None) or getattr(fase_obj, "thd_i_pct", None)
        if thd is None:
            thd = getattr(fase_obj, "thd_v_porcentaje", None) or getattr(fase_obj, "thd_v_pct", None)

    if p is None:
        p = getattr(lectura, f"potencia_activa_{fase}", None)
    if q is None:
        q = getattr(lectura, f"potencia_reactiva_{fase}", None)
    if s is None:
        s = getattr(lectura, f"potencia_aparente_{fase}", None)
    if thd is None:
        thd = (
            getattr(lectura, f"thd_i_{fase}", None)
            or getattr(lectura, f"thd_i_pct_{fase}", None)
            or getattr(lectura, f"thd_{fase}", None)
        )

    if p is None or q is None or s is None:
        return None

    p_val = float(p.vatios) if hasattr(p, "vatios") else float(p)
    q_val = float(q.var) if hasattr(q, "var") else float(q)
    s_val = float(s.va) if hasattr(s, "va") else float(s)

    if p_val == 0.0 and q_val == 0.0 and s_val == 0.0:
        return None

    s_teorica = math.sqrt(p_val**2 + q_val**2)
    if s_teorica <= 0:
        return None

    thd_num = None
    if thd is not None:
        try:
            thd_num = float(thd)
        except (TypeError, ValueError):
            thd_num = None

    if thd_num is not None and thd_num >= 0.0:
        d_val = s_teorica * (thd_num / 100.0)
        s_esperada = math.sqrt(s_teorica**2 + d_val**2)
        if s_val < s_teorica * 0.85:
            return 100.0 * (s_teorica - s_val) / s_teorica
        error_pct = 100.0 * abs(s_val - s_esperada) / s_esperada
        return error_pct if error_pct > 15.0 else None

    if s_val < s_teorica * 0.85:
        return 100.0 * (s_teorica - s_val) / s_teorica
    if s_val > s_teorica:
        error_exceso = 100.0 * (s_val - s_teorica) / s_teorica
        return error_exceso if error_exceso > 25.0 else None
    return None


def _validar_coherencia_fasorial(
    lectura: Any,
    dispositivo_id: str,
    recorded_at: datetime,
    repo_telemetria: RepositorioTelemetriaPort,
    logger: LoggerPort | None,
) -> None:
    """Capa 1: Valida coherencia fasorial (IEEE 1459). Registra anomalía si error_s > 15%."""
    try:
        errores = []
        for fase in ["r", "s", "t"]:
            err = _calcular_error_fasorial_fase(lectura, fase)
            if err is not None:
                errores.append(err)

        if errores:
            max_error = max(errores)
            if max_error > 15.0:  # Umbral: 15%
                repo_telemetria.guardar_anomalia(dispositivo_id, max_error, recorded_at)
                if logger:
                    logger.warning(
                        "coherencia_baja_detectada",
                        device_id=dispositivo_id,
                        error_s_pct=round(max_error, 2),
                        recorded_at=recorded_at.isoformat(),
                    )
    except Exception as e:
        if logger:
            logger.exception("error_validar_coherencia", error=str(e))


def _monitorear_lag(
    dispositivo_id: str,
    device_uid: str,
    recorded_at: datetime,
    logger: LoggerPort | None,
    fuente: str | None = None,
) -> float:
    lag_seg = get_monitor_lag_telemetria().registrar_muestra(
        dispositivo_id=dispositivo_id,
        device_uid=device_uid,
        recorded_at=recorded_at,
    )
    if logger and lag_seg >= UMBRAL_LAG_ADVERTENCIA_SEGUNDOS:
        extra = {"fuente": fuente} if fuente else {}
        logger.warning(
            "telemetria_recibida_con_lag",
            device_uid=device_uid,
            dispositivo_id=dispositivo_id,
            lag_segundos=round(lag_seg, 2),
            umbral_segundos=UMBRAL_LAG_ADVERTENCIA_SEGUNDOS,
            recorded_at=recorded_at.isoformat(),
            **extra,
        )
    return lag_seg


class IngestarTelemetriaUseCase:
    """Caso de uso de orquestación de ingesta y normalización de telemetría MQTT."""

    _ultimas_persistencias: ClassVar[dict[str, datetime]] = {}
    _lock: ClassVar[threading.Lock] = threading.Lock()

    @classmethod
    def limpiar_estado(cls) -> None:
        """Vacía todo el estado en memoria de la ingesta: cachés de dispositivos, throttle y alertas (útil para pruebas)."""
        ResolvedorDispositivoIngesta.limpiar_cache()
        ProcesadorAlertasIngesta.limpiar_estado()
        RepositorioConfiguracionDispositivo.get_instancia_global().limpiar_cache()
        configurar_integrador_compartido(lambda _dispositivo_id: None, frozenset())
        with cls._lock:
            cls._ultimas_persistencias.clear()

    def __init__(
        self,
        repo_dispositivos: RepositorioDispositivosPort,
        repo_telemetria: RepositorioTelemetriaPort,
        publicador: PublicadorEventosPort | None = None,
        logger: LoggerPort | None = None,
        granularidad_segundos: int = 300,
        permitir_auto_registro: bool = True,
        disponibilidad_use_case: GestionarDisponibilidadUseCase | None = None,
        capturador_campana: CapturadorCampanaIngesta | None = None,
    ) -> None:
        self.repo_dispositivos = repo_dispositivos
        self.repo_telemetria = repo_telemetria
        self.publicador = publicador
        self.logger = logger
        self.granularidad_segundos = granularidad_segundos
        self.permitir_auto_registro = permitir_auto_registro
        self.disponibilidad_use_case = disponibilidad_use_case
        self.capturador_campana = capturador_campana
        self.procesador_instantaneas = ProcesadorLecturasInstantaneas()
        self._harmonics = IngestarHarmonicsThdUseCase(repo_telemetria, granularidad_segundos, logger)

    def _es_casillero_nuevo(self, clave: str, recorded_at: datetime) -> bool:
        """Se persiste una lectura por casillero (`timestamp // granularidad`), la primera que llega (#599).

        No se exige una separación mínima: con la hora en :00/:01 llegan lecturas a 299 s y se perderían. Una lectura
        atrasada (casillero igual o anterior al último guardado) no se persiste.
        """
        if self.granularidad_segundos <= 0:
            return True
        with self._lock:
            ultima = self._ultimas_persistencias.get(clave)
        if ultima is None:
            return True
        return recorded_at.timestamp() // self.granularidad_segundos > ultima.timestamp() // self.granularidad_segundos

    def _parse_timestamp(self, ts_val: Any) -> datetime:
        return TelemetriaPayloadParser.parse_timestamp(ts_val)

    def _parse_fase(self, data: Any, suffix: str = "") -> MedicionFase:
        return TelemetriaPayloadParser.parse_fase(data, suffix=suffix)

    def _obtener_o_crear_dispositivo(
        self,
        mac_raw: str,
        dev_info: dict[str, Any] | None = None,
        ahora: datetime | None = None,
        hora_recepcion: datetime | None = None,
    ) -> Dispositivo | None:
        return ResolvedorDispositivoIngesta.obtener_o_crear_dispositivo(
            mac_raw=mac_raw,
            dev_info=dev_info,
            ahora=ahora,
            repo_dispositivos=self.repo_dispositivos,
            permitir_auto_registro=self.permitir_auto_registro,
            logger=self.logger,
            hora_recepcion=hora_recepcion or datetime.now(timezone.utc),
        )

    def _auto_resolver_alertas_si_corresponde(
        self,
        dispositivo_id: str,
        mac_raw: str,
        tipos_alerta: list[str],
        recorded_at: datetime,
    ) -> None:
        ProcesadorAlertasIngesta._auto_resolver_alertas(
            dispositivo_id=dispositivo_id,
            mac_raw=mac_raw,
            tipos_alerta=tipos_alerta,
            recorded_at=recorded_at,
            repo_telemetria=self.repo_telemetria,
            publicador=self.publicador,
            logger=self.logger,
        )

    def ejecutar(self, topico: str, payload: dict[str, Any], hora_recepcion: datetime | None = None) -> None:
        if not isinstance(payload, dict):
            return

        partes = topico.split("/")
        if len(partes) < 4:
            return
        # Pro15 (`pro15/{MAC}/{sub}/v1`) tiene su propio despacho por medidor. Acá `partes[2]` sería el
        # subtópico (`inst`), y el resolvedor lo registraría como dispositivo. Nunca se toma por MAC.
        if partes[0] == "pro15":
            return

        mac_raw = partes[2]
        subtopico = partes[3]

        if subtopico == "conf" and len(partes) >= 5 and partes[4] == "com":
            # Eco del propio comando saliente del backend (el broker reenvía al backend
            # sus propias publicaciones en un tópico al que también está suscripto).
            # No es actividad genuina del dispositivo: no marcar online ni retransmitir.
            if self.logger:
                self.logger.debug("mqtt_eco_comando_propio_ignorado", topico=topico)
            return

        dev_info = payload.get("device_info") if isinstance(payload.get("device_info"), dict) else None
        recorded_at = self._parse_timestamp(payload.get("timestamp") or payload.get("t") or payload.get("time"))
        dispositivo = self._obtener_o_crear_dispositivo(mac_raw, dev_info, recorded_at, hora_recepcion)

        if dispositivo is not None and not dispositivo.esta_activo:
            if self.logger:
                self.logger.info(
                    "telemetria_descartada_entidad_suspendida",
                    dispositivo_id=dispositivo.id,
                    mensaje="Telemetría descartada: planta o entidad suspendida",
                )
            return

        # harmonics no se retransmite en vivo: no es una lectura instantánea del dispositivo.
        if self.publicador and subtopico not in ("inst", "harmonics"):
            self.publicador.publicar_telemetria_en_vivo(topico, payload)

        if dispositivo is None:
            return

        self.procesar_con_dispositivo(topico, mac_raw, subtopico, payload, dispositivo, recorded_at)

    def procesar_con_dispositivo(
        self,
        topico: str,
        mac_raw: str,
        subtopico: str,
        payload: dict[str, Any],
        dispositivo: Dispositivo,
        recorded_at: datetime,
    ) -> None:
        """Despacha un subtópico ya resuelto a su dispositivo (un medidor concreto).

        Lo usa el despacho Pro15, que resuelve (MAC, medidor_id) antes de llamar acá.
        """
        if not dispositivo.esta_activo:
            if self.logger:
                self.logger.info(
                    "telemetria_descartada_entidad_suspendida",
                    dispositivo_id=dispositivo.id,
                    mensaje="Telemetría descartada: planta o entidad suspendida",
                )
            return

        if subtopico == "inst":
            self._procesar_instantanea(topico, mac_raw, payload, dispositivo, recorded_at)
        elif subtopico in ("acc", "energyio"):
            self._procesar_energia(payload, dispositivo, recorded_at, fuente=subtopico)
        elif subtopico == "status":
            self._procesar_status(payload, dispositivo, recorded_at)
        elif subtopico == "event":
            self._procesar_event(payload, dispositivo)
        elif subtopico == "harmonics":
            self._harmonics.ejecutar(dispositivo.id, payload, datetime.now(timezone.utc))

    def _procesar_instantanea(
        self,
        topico: str,
        mac_raw: str,
        payload: dict[str, Any],
        dispositivo: Dispositivo,
        recorded_at: datetime,
    ) -> None:
        lectura = self.procesador_instantaneas.procesar(payload, dispositivo, recorded_at)

        if self.publicador:
            self.publicador.publicar_telemetria_en_vivo(
                topico,
                TelemetriaMapper.instantanea_to_dto(lectura, dispositivo=dispositivo).model_dump(mode="json"),
            )

        p_tot = lectura.potencia_activa_total.vatios if lectura.potencia_activa_total else None
        if p_tot is not None:
            integrador_compartido().registrar_si_opt_in(dispositivo, recorded_at, float(p_tot))
        if self.disponibilidad_use_case is not None and p_tot is not None:
            self.disponibilidad_use_case.clasificar_lectura(dispositivo.id, float(p_tot), recorded_at)

        # Sumidero paralelo: si hay una campaña abierta, esta lectura se guarda a caudal
        # completo en `campaign_samples`. No altera el downsampling de más abajo, que
        # sigue decidiendo por su cuenta qué va a la serie permanente.
        if self.capturador_campana is not None:
            self.capturador_campana.capturar(dispositivo.id, lectura)

        ProcesadorAlertasIngesta.procesar_alertas(
            dispositivo=dispositivo,
            mac_raw=mac_raw,
            lectura=lectura,
            recorded_at=recorded_at,
            repo_telemetria=self.repo_telemetria,
            publicador=self.publicador,
            logger=self.logger,
        )

        debe_persistir = self._es_casillero_nuevo(dispositivo.id, recorded_at)
        if debe_persistir:
            self.repo_telemetria.guardar_instantanea(lectura)
            with self._lock:
                self._ultimas_persistencias[dispositivo.id] = recorded_at
            # Capa 1: Validar coherencia fasorial
            self._validar_coherencia_instantanea(lectura, dispositivo.id, recorded_at)

        lag_seg = _monitorear_lag(dispositivo.id, dispositivo.device_uid.valor, recorded_at, self.logger)

        if self.logger:
            fp_tot = lectura.factor_potencia_total.valor if lectura.factor_potencia_total else None
            self.logger.info(
                "telemetria_instantanea_procesada",
                device_uid=dispositivo.device_uid.valor,
                p_activa_W=float(p_tot) if p_tot is not None else None,
                fp=float(fp_tot) if fp_tot is not None else None,
                persistido_db=debe_persistir,
                lag_segundos=round(lag_seg, 2),
            )

    def _procesar_energia(
        self,
        payload: dict[str, Any],
        dispositivo: Dispositivo,
        recorded_at: datetime,
        fuente: str,
    ) -> None:
        fases_con_ti = AnalizadorMetrologicoService.fases_con_ti_como_lista(
            getattr(dispositivo, "fases_con_ti", "R,S,T")
        )
        acumulado = TelemetriaPayloadParser.parsear_acumulado(
            payload,
            dispositivo.id,
            recorded_at,
            fases_con_ti=fases_con_ti,
            fuente=fuente,
            orden_fases=getattr(dispositivo, "orden_fases", None),
            invertido=getattr(dispositivo, "invertido", False),
        )

        acumulado = integrador_compartido().aplicar(dispositivo, acumulado)

        # WP3 (D5, nivel ③): el medidor publica acumulados cada ~2 s, pero para
        # energía diaria/mensual solo importa el último valor de cada ventana —
        # el mismo throttle que ya usa _procesar_instantanea. La clave incluye
        # `fuente`: acc y energyio tienen ventanas independientes, si no, el que
        # llega primero en la ventana "gana el turno" y descarta al otro aunque
        # sea el prioritario (D1) el que quedó afuera — la prioridad la resuelve
        # guardar_energia en el momento en que SÍ llega a persistir, no acá.
        clave_throttle = f"{dispositivo.id}:energia:{fuente}"
        debe_persistir = self._es_casillero_nuevo(clave_throttle, recorded_at)

        if debe_persistir:
            # D1: energyio (registro total del equipo) prioriza sobre acc (suma de
            # fases, respaldo) cuando ambos publican el mismo instante.
            self.repo_telemetria.guardar_energia(acumulado, prioritario=(fuente == "energyio"))
            with self._lock:
                self._ultimas_persistencias[clave_throttle] = recorded_at

        _monitorear_lag(dispositivo.id, dispositivo.device_uid.valor, recorded_at, self.logger, fuente=fuente)

        if self.logger:
            e_act = acumulado.energia_activa_neta.kwh if acumulado.energia_activa_neta else None
            self.logger.debug(
                "telemetria_energia_procesada",
                device_uid=dispositivo.device_uid.valor,
                kwh=float(e_act) if e_act is not None else None,
                persistido_db=debe_persistir,
            )

    def _procesar_status(
        self,
        payload: dict[str, Any],
        dispositivo: Dispositivo,
        recorded_at: datetime,
    ) -> None:
        log = TelemetriaPayloadParser.parsear_log_estado(payload, dispositivo.id, recorded_at)
        self.repo_telemetria.guardar_log_estado(log)
        ProcesadorAlertasIngesta.evaluar_conectividad(
            dispositivo=dispositivo,
            mac_raw=dispositivo.device_uid.valor,
            payload=payload,
            recorded_at=recorded_at,
            repo_telemetria=self.repo_telemetria,
            publicador=self.publicador,
            logger=self.logger,
        )

    def _procesar_event(self, payload: dict[str, Any], dispositivo: Dispositivo) -> None:
        alerta = TelemetriaPayloadParser.parsear_alerta_evento(payload, dispositivo.id)
        self.repo_telemetria.guardar_alerta(alerta)

    def _validar_coherencia_instantanea(self, lectura: Any, dispositivo_id: str, recorded_at: datetime) -> None:
        _validar_coherencia_fasorial(lectura, dispositivo_id, recorded_at, self.repo_telemetria, self.logger)


__all__ = [
    "IngestarTelemetriaUseCase",
    "acotar_payload_bruto",
    "parse_fase",
    "parse_timestamp",
    "sanear_entero",
    "sanear_ip",
]
