"""src/infrastructure/paho_mqtt/mqtt_listener.py."""

import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from src.adapters.gateways.dispositivos_datos_maestros_gateway import DispositivosConDatosMaestrosGateway
from src.application.use_cases.gestionar_disponibilidad import GestionarDisponibilidadUseCase
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.domain.telemetria.ports import NotificadoresFactoryPort, PublicadorEventosPort
from src.domain.telemetria.services import FiltroDeduplicacionService
from src.domain.telemetria.servicios.consumo_mqtt import AcumuladorConsumoHorario, uid_desde_topico
from src.infrastructure.paho_mqtt.decodificacion_payload import decodificar_payload
from src.infrastructure.paho_mqtt.ingesta_sin_escritura import sin_escritura_si
from src.infrastructure.paho_mqtt.latido_automate import procesar_latido
from src.infrastructure.paho_mqtt.metricas_deduplicacion import ContadorDuplicadosMqtt
from src.infrastructure.paho_mqtt.mqtt_buffer import BufferMensajesMQTT, MensajeBuffer
from src.infrastructure.paho_mqtt.volcador_consumo_mqtt import VolcadorConsumoMqtt
from src.infrastructure.settings.config import Settings, get_settings
from src.infrastructure.settings.logger import get_logger
from src.infrastructure.sqlalchemy.database import get_session_factory
from src.infrastructure.sqlalchemy.mysql_repositories import (
    MySQLDispositivosRepository,
    MySQLEventosDisponibilidadRepository,
    MySQLMaquinasRepository,
    MySQLParadasProgramadasRepository,
    MySQLTelemetriaRepository,
)
from src.infrastructure.sqlalchemy.repositories.cargas_repository import MySQLCargasRepository
from src.infrastructure.sqlalchemy.repositories.estados_entrada_automate_repository import (
    MySQLEstadosEntradaAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.lecturas_variable_automate_repository import (
    MySQLLecturasVariableAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.produccion_automate_repository import (
    MySQLProduccionAutomateRepository,
)
from src.infrastructure.sqlalchemy.repositories.transiciones_conectividad_repository import (
    MySQLTransicionesConectividadRepository,
)
from src.infrastructure.yaml.repositories.organizaciones_repository import YamlOrganizacionesRepository

logger = get_logger("mqtt_listener")


def _configurar_notificador_alertas(
    settings,
    notificadores_factory: NotificadoresFactoryPort | None = None,
) -> None:
    from src.application.use_cases.ingesta.procesador_alertas_ingesta import (
        ProcesadorAlertasIngesta,
    )
    from src.infrastructure.settings.notificadores_factory import ProduccionNotificadoresFactory

    factory = notificadores_factory or ProduccionNotificadoresFactory(settings)
    notificador = factory.notificador_alertas()
    dests = [d.strip() for d in settings.ALERTAS_EMAIL_DESTINATARIOS.split(",") if d.strip()]
    ProcesadorAlertasIngesta.configurar_notificador(notificador, dests)

    from src.infrastructure.fastapi.vigilancia_conectividad import configurar_notificador_offline

    configurar_notificador_offline(settings, notificadores_factory=factory)


def _configurar_umbral_potencia_negativa(settings) -> None:
    """Aparte del notificador: el umbral rige también con los correos apagados."""
    from src.application.use_cases.ingesta.procesador_alertas_ingesta import ProcesadorAlertasIngesta

    ProcesadorAlertasIngesta.fraccion_minima_s = settings.ALERTA_POTENCIA_NEGATIVA_MIN_PCT_S / 100


def _configurar_energia_desde_potencia(session_factory) -> None:
    """Opt-in de #93: ancla de energía desde la base (una sesión corta por consulta) y medidores declarados en el YAML.

    Sin medidores declarados, el ancla no se consulta y todos siguen con el contador.
    """
    from src.application.services.energia_potencia_corregida import (
        configurar_integrador_compartido,
        ultima_energia_kwh,
    )
    from src.infrastructure.fastapi.dependencies import repo_organizaciones_resuelto
    from src.infrastructure.sqlalchemy.repositories.telemetria_repository import MySQLTelemetriaRepository

    def ancla(dispositivo_id: str) -> float | None:
        db = session_factory()
        try:
            return ultima_energia_kwh(MySQLTelemetriaRepository(db), dispositivo_id)
        except Exception as exc:
            logger.warning("ancla_energia_desde_potencia_fallida", dispositivo_id=dispositivo_id, error=str(exc))
            return None
        finally:
            db.close()

    opt_in = repo_organizaciones_resuelto().dispositivos_con_energia_desde_potencia_corregida()
    configurar_integrador_compartido(ancla, opt_in)


def _configurar_cache_calibracion(session_factory) -> None:
    """Caché en memoria (TTL 60 s) de la calibración TI: la ingesta no consulta SQL por mensaje (#243)."""
    from src.application.services.repositorio_configuracion_dispositivo import RepositorioConfiguracionDispositivo
    from src.infrastructure.sqlalchemy.repositories.configuracion_dispositivo_loader import crear_cargador_sql

    RepositorioConfiguracionDispositivo.configurar_global(crear_cargador_sql(session_factory), ttl_segundos=60.0)


@dataclass(frozen=True)
class _ContextoDespachoMQTT:
    repo_disp: Any
    repo_telem: Any
    disponibilidad_use_case: Any
    publicador: PublicadorEventosPort | None
    permitir_auto_registro: bool
    repo_cargas: Any = None
    repo_estados_automate: Any = None
    desvio_maximo_s: float = 5.0
    zona_automate: str = "UTC"
    repo_produccion_automate: Any = None
    repo_transiciones_automate: Any = None
    repo_lecturas_automate: Any = None
    variables_automate: Any = None


def _despachar_mensaje_mqtt(
    topic: str,
    payload: dict | list,
    ctx: _ContextoDespachoMQTT,
) -> None:
    if topic.startswith("auto24v4m/"):
        from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase

        automate_use_case = IngestarAutomateUseCase(
            repo_dispositivos=ctx.repo_disp,
            disponibilidad_use_case=ctx.disponibilidad_use_case,
            logger=logger,
            permitir_auto_registro=ctx.permitir_auto_registro,
            repo_cargas=ctx.repo_cargas,
            repo_estados=ctx.repo_estados_automate,
            desvio_maximo_s=ctx.desvio_maximo_s,
            zona_automate=ctx.zona_automate,
            repo_produccion=ctx.repo_produccion_automate,
            repo_transiciones=ctx.repo_transiciones_automate,
            repo_lecturas=ctx.repo_lecturas_automate,
            variables=ctx.variables_automate,
        )
        automate_use_case.ejecutar(topic, payload)
    elif topic.startswith("pro15/"):
        # Pro15: un topic con varios medidores (lista por medidor). Su despacho resuelve (MAC, medidor_id).
        from src.application.use_cases.ingesta.ingestar_pro15 import IngestarPro15UseCase

        telemetria = IngestarTelemetriaUseCase(
            repo_dispositivos=ctx.repo_disp,
            repo_telemetria=ctx.repo_telem,
            publicador=ctx.publicador,
            logger=logger,
            permitir_auto_registro=ctx.permitir_auto_registro,
            disponibilidad_use_case=ctx.disponibilidad_use_case,
        )
        IngestarPro15UseCase(
            repo_dispositivos=ctx.repo_disp,
            repo_telemetria=ctx.repo_telem,
            telemetria=telemetria,
            publicador=ctx.publicador,
            logger=logger,
            permitir_auto_registro=ctx.permitir_auto_registro,
        ).ejecutar(topic, payload)
    elif isinstance(payload, dict):
        use_case = IngestarTelemetriaUseCase(
            repo_dispositivos=ctx.repo_disp,
            repo_telemetria=ctx.repo_telem,
            publicador=ctx.publicador,
            logger=logger,
            permitir_auto_registro=ctx.permitir_auto_registro,
            disponibilidad_use_case=ctx.disponibilidad_use_case,
        )
        use_case.ejecutar(topic, payload)


def _crear_cliente_mqtt(settings: Settings) -> mqtt.Client:
    client = mqtt.Client(
        CallbackAPIVersion.VERSION2,
        client_id=settings.MQTT_CLIENT_ID,
        clean_session=settings.MQTT_CLEAN_SESSION,
    )
    if settings.MQTT_USERNAME and settings.MQTT_PASSWORD:
        client.username_pw_set(settings.MQTT_USERNAME, settings.MQTT_PASSWORD)

    client.reconnect_delay_set(settings.MQTT_RECONNECT_MIN_DELAY_SEG, settings.MQTT_RECONNECT_MAX_DELAY_SEG)

    if settings.MQTT_TLS_ENABLED:
        if settings.MQTT_TLS_CERTFILE and settings.MQTT_TLS_KEYFILE:
            client.tls_set(
                ca_certs=settings.MQTT_TLS_CA_CERTS,
                certfile=settings.MQTT_TLS_CERTFILE,
                keyfile=settings.MQTT_TLS_KEYFILE,
            )
        else:
            client.tls_set(ca_certs=settings.MQTT_TLS_CA_CERTS)
    return client


def _es_desconexion_limpia(reason_code: Any) -> bool:
    return reason_code == 0 or getattr(reason_code, "value", None) == 0 or str(reason_code) in ("0", "Success")


def _es_retenido_de_medidor(msg: Any) -> bool:
    """El broker repite el último valor retenido en cada suscripción: no indica que el medidor esté transmitiendo (#323).

    No se pierden datos: el mensaje ya llegó en vivo o, si el backend estaba caído, llega encolado en la sesión
    persistente (`MQTT_CLEAN_SESSION=False`), en los dos casos sin la marca. En el Automate un retenido puede ser el
    aviso de desconexión, así que no se descarta.
    """
    return bool(getattr(msg, "retain", False)) and msg.topic.startswith(("m/wifi/", "pro15/"))


def _registrar_log_paho(client, userdata, level, buf):
    if level == mqtt.MQTT_LOG_ERR:
        logger.error("mqtt_paho_log", mensaje=buf)
    elif level == mqtt.MQTT_LOG_WARNING:
        logger.warning("mqtt_paho_log", mensaje=buf)
    elif level == mqtt.MQTT_LOG_DEBUG:
        logger.debug("mqtt_paho_log", mensaje=buf)
    else:
        logger.info("mqtt_paho_log", mensaje=buf)


class MQTTListener:
    def __init__(self, publicador_eventos: PublicadorEventosPort | None = None):
        self.settings = get_settings()
        self.publicador = publicador_eventos
        self.session_factory = get_session_factory()

        self.client = _crear_cliente_mqtt(self.settings)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message
        self.client.on_subscribe = self._on_subscribe
        self.client.on_log = self._on_log

        self._executor = ThreadPoolExecutor(max_workers=self.settings.MQTT_WORKER_MAX_THREADS)
        self._dedup = FiltroDeduplicacionService(self.settings.MQTT_DEDUP_VENTANA_SEGUNDOS)
        self._contador_duplicados = ContadorDuplicadosMqtt()
        self._esta_conectado = False
        self.is_running = False

        self._stop_reintentos = threading.Event()
        self._hilo_reintentos: threading.Thread | None = None
        self._buffer = BufferMensajesMQTT(
            max_size=self.settings.MQTT_BUFFER_MAX_SIZE,
            backoff_base_s=self.settings.MQTT_RETRY_BACKOFF_BASE_S,
            backoff_max_s=self.settings.MQTT_RETRY_BACKOFF_MAX_S,
            on_descarte=self._on_buffer_descarte,
        )
        self._consumo = AcumuladorConsumoHorario()
        self._volcador_consumo = VolcadorConsumoMqtt(self._consumo, self.session_factory)

        if self.settings.ALERTAS_EMAIL_HABILITADAS:
            _configurar_notificador_alertas(self.settings)
        _configurar_umbral_potencia_negativa(self.settings)
        _configurar_energia_desde_potencia(self.session_factory)
        _configurar_cache_calibracion(self.session_factory)

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            self._esta_conectado = True
            logger.info(
                "mqtt_conectado",
                broker_host=self.settings.MQTT_BROKER_HOST,
                broker_port=self.settings.MQTT_BROKER_PORT,
            )
            for topico in self.settings.topic_prefixes:
                client.subscribe(topico, qos=1)
                logger.info("mqtt_suscrito", topico=topico)
        else:
            self._esta_conectado = False
            logger.error("mqtt_error_conexion", codigo=str(reason_code))

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        self._esta_conectado = False
        es_limpia = _es_desconexion_limpia(reason_code)
        if es_limpia:
            logger.info("mqtt_desconexion_limpia", codigo=str(reason_code))
        else:
            logger.warning("mqtt_desconectado_anormal", codigo=str(reason_code))
        if not es_limpia and self.is_running:
            try:
                client.reconnect()
            except Exception as e:
                logger.warning("mqtt_reconexion_fallida", error=str(e))

    def _on_subscribe(self, client, userdata, mid, granted_qos, properties=None):
        logger.info("mqtt_suscripcion_confirmada", mid=mid, granted_qos=list(granted_qos))
        if any(q == 128 for q in granted_qos):
            logger.error("mqtt_suscripcion_rechazada", mid=mid, granted_qos=list(granted_qos))

    _on_log = staticmethod(_registrar_log_paho)

    def _on_message(self, client, userdata, msg):
        topic = msg.topic
        if topic.endswith("/conf/com"):
            # Eco de un comando propio (suscripción a m/wifi/#): ya quedó como mqtt_comando_publicado.
            logger.debug("mqtt_eco_comando_propio_descartado", topico=topic)
            return
        if topic.endswith("/ka"):
            # Única señal de presencia del Automate ocioso (#537); retenido por el broker no dice nada del presente.
            if topic.startswith("auto24v4m/") and not getattr(msg, "retain", False):
                self._executor.submit(
                    procesar_latido, self.session_factory, self.settings.INGESTA_PERSISTENCIA_HABILITADA, topic
                )
            else:
                logger.debug("mqtt_keepalive_descartado", topico=topic)
            return
        if _es_retenido_de_medidor(msg):
            logger.debug("mqtt_retenido_descartado", topico=topic)
            return
        payload_bytes = msg.payload
        payload = decodificar_payload(topic, payload_bytes, self.settings.MQTT_MAX_PAYLOAD_BYTES, logger)
        if payload is None:
            return

        logger.debug("mqtt_mensaje_recibido", topico=topic, tamano_bytes=len(payload_bytes))
        uid = uid_desde_topico(topic)
        if uid:
            self._consumo.registrar(uid, len(payload_bytes), datetime.now(timezone.utc))

        clave_dedup = f"{topic}:{hashlib.sha256(payload_bytes).hexdigest()}"
        if self._dedup.es_duplicado(clave_dedup):
            self.metricas_duplicados.registrar(topic)
            logger.info("mqtt_mensaje_duplicado", topico=topic)
            return

        self._executor.submit(self._procesar_mensaje, topic, payload)

    def _on_buffer_descarte(self, descartado: MensajeBuffer) -> None:
        logger.warning(
            "mqtt_buffer_lleno_descarte",
            topico=descartado.topic,
            tamano_maximo=getattr(self.settings, "MQTT_BUFFER_MAX_SIZE", 1000),
            intentos_previos=descartado.intentos,
            timestamp_ingreso=descartado.timestamp_ingreso,
        )

    @property
    def buffer(self) -> BufferMensajesMQTT:
        if not hasattr(self, "_buffer"):
            max_size = getattr(self.settings, "MQTT_BUFFER_MAX_SIZE", 1000)
            backoff_base = getattr(self.settings, "MQTT_RETRY_BACKOFF_BASE_S", 2.0)
            backoff_max = getattr(self.settings, "MQTT_RETRY_BACKOFF_MAX_S", 60.0)
            self._buffer = BufferMensajesMQTT(
                max_size=max_size,
                backoff_base_s=backoff_base,
                backoff_max_s=backoff_max,
                on_descarte=self._on_buffer_descarte,
            )
        return self._buffer

    @property
    def metricas_duplicados(self) -> ContadorDuplicadosMqtt:
        """Instancia del contador thread-safe de duplicados."""
        if not hasattr(self, "_contador_duplicados"):
            self._contador_duplicados = ContadorDuplicadosMqtt()
        return self._contador_duplicados

    @property
    def contador_duplicados(self) -> int:
        """Total acumulado de mensajes MQTT duplicados descartados."""
        return self.metricas_duplicados.total

    def obtener_contador_duplicados(self, topico: str | None = None) -> int:
        """Retorna el conteo acumulado de duplicados descartados total o por tópico."""
        return self.metricas_duplicados.obtener(topico)

    def duplicados_por_topico(self) -> dict[str, int]:
        """Copia del mapa de duplicados descartados agrupados por tópico."""
        return self.metricas_duplicados.por_topico()

    def _ejecutar_ingesta(self, topic: str, payload: dict | list) -> None:
        """Abre sesión de BD y ejecuta la ingesta correspondiente."""
        db = self.session_factory()
        try:
            # Réplica de solo lectura (decisión 2026-10-29): con la persistencia apagada, ningún repositorio escribe.
            sin_escritura = not self.settings.INGESTA_PERSISTENCIA_HABILITADA
            repo_disp_base = sin_escritura_si(
                sin_escritura,
                MySQLDispositivosRepository(db),
            )
            if self.settings.TOPOLOGIA_BACKEND == "yaml":
                repo_disp = DispositivosConDatosMaestrosGateway(
                    base=repo_disp_base,
                    organizaciones=YamlOrganizacionesRepository(),
                )
            else:
                repo_disp = repo_disp_base
            repo_telem = sin_escritura_si(sin_escritura, MySQLTelemetriaRepository(db))
            disponibilidad_use_case = GestionarDisponibilidadUseCase(
                repo_maquinas=MySQLMaquinasRepository(db),
                repo_eventos=sin_escritura_si(sin_escritura, MySQLEventosDisponibilidadRepository(db)),
                repo_paradas=MySQLParadasProgramadasRepository(db),
            )

            _despachar_mensaje_mqtt(
                topic=topic,
                payload=payload,
                ctx=_ContextoDespachoMQTT(
                    repo_disp=repo_disp,
                    repo_telem=repo_telem,
                    disponibilidad_use_case=disponibilidad_use_case,
                    publicador=self.publicador,
                    permitir_auto_registro=self.settings.MQTT_AUTO_REGISTER_DEVICES,
                    repo_cargas=MySQLCargasRepository(db),
                    repo_estados_automate=sin_escritura_si(sin_escritura, MySQLEstadosEntradaAutomateRepository(db)),
                    desvio_maximo_s=self.settings.AUTOMATE_DESVIO_MAX_S,
                    zona_automate=self.settings.AUTOMATE_TZ,
                    repo_produccion_automate=sin_escritura_si(sin_escritura, MySQLProduccionAutomateRepository(db)),
                    repo_transiciones_automate=sin_escritura_si(
                        sin_escritura, MySQLTransicionesConectividadRepository(db)
                    ),
                    repo_lecturas_automate=sin_escritura_si(sin_escritura, MySQLLecturasVariableAutomateRepository(db)),
                    variables_automate=self.settings.variables_automate,
                ),
            )
        finally:
            db.close()

    def _procesar_mensaje(self, topic: str, payload: dict | list) -> None:
        try:
            self._ejecutar_ingesta(topic, payload)
        except Exception as e:
            logger.error("mqtt_error_procesamiento", topico=topic, error=str(e), exc_info=True)
            self.buffer.encolar(topic, payload, error=str(e))
            logger.warning(
                "mqtt_mensaje_encolado_buffer",
                topico=topic,
                tamano_buffer=len(self.buffer),
                error=str(e),
            )

    def _bucle_reintentos(self) -> None:
        """Hilo de fondo que reintenta periódicamente los mensajes encolados en el buffer."""
        stop_ev = getattr(self, "_stop_reintentos", None)
        while stop_ev is not None and not stop_ev.wait(timeout=1.0):
            if len(self.buffer) > 0:
                try:
                    recuperados = self.buffer.procesar_pendientes(self._ejecutar_ingesta)
                    if recuperados > 0:
                        logger.info(
                            "mqtt_buffer_mensajes_recuperados",
                            recuperados=recuperados,
                            restantes=len(self.buffer),
                        )
                except Exception as e:
                    logger.debug("mqtt_buffer_reintento_fallido", error=str(e))

    def procesar_buffer_pendiente(self, ignorar_backoff: bool = True) -> int:
        """Fuerza el reprocesamiento inmediato de los mensajes en el buffer."""
        return self.buffer.procesar_pendientes(self._ejecutar_ingesta, ignorar_backoff=ignorar_backoff)

    def esta_conectado(self) -> bool:
        return self._esta_conectado

    def publicar_comando(self, topico: str, payload: dict) -> bool:
        if not self.settings.MQTT_COMANDOS_HABILITADOS:
            # Réplica de solo lectura: no se escribe hacia los medidores. Cubre también la renovación de ráfaga.
            logger.info("mqtt_comando_bloqueado_solo_lectura", topico=topico)
            return False
        if not self._esta_conectado:
            logger.warning("mqtt_comando_no_enviado_desconectado", topico=topico)
            return False
        try:
            payload_str = json.dumps(payload)
            self.client.publish(topico, payload_str, qos=1)
            logger.info("mqtt_comando_publicado", topico=topico, payload=payload)
            return True
        except Exception as e:
            logger.exception("mqtt_error_publicar_comando", topico=topico, error=str(e))
            return False

    def activar_tiempo_real_dispositivo(self, device_uid: str, segundos: int = 120) -> bool:
        """Envía el comando nativo realtime_sync_mode al medidor físico por MQTT."""
        uid_limpio = device_uid.replace(":", "").replace("-", "").upper()
        comando = {"correlatorid": int(time.time()), "set": "realtime_sync_mode", "payload": {"time_s": segundos}}
        return self.publicar_comando(f"m/wifi/{uid_limpio}/conf/com", comando)

    def start(self):
        logger.info("iniciando_mqtt_listener")
        self.is_running = True
        if hasattr(self, "_stop_reintentos"):
            self._stop_reintentos.clear()
            self._hilo_reintentos = threading.Thread(
                target=self._bucle_reintentos,
                name="mqtt-buffer-retry",
                daemon=True,
            )
            self._hilo_reintentos.start()
            self._volcador_consumo.iniciar()

        try:
            self.client.connect_async(
                self.settings.MQTT_BROKER_HOST,
                self.settings.MQTT_BROKER_PORT,
                keepalive=60,
            )
            self.client.loop_start()
        except Exception as e:
            logger.warning("mqtt_conexion_inmediata_fallida", error=str(e))

    def stop(self):
        logger.info("deteniendo_mqtt_listener")
        self.is_running = False
        if hasattr(self, "_stop_reintentos"):
            self._stop_reintentos.set()
            if self._hilo_reintentos and self._hilo_reintentos.is_alive():
                self._hilo_reintentos.join(timeout=2.0)

        try:
            self.client.loop_stop()
            self.client.disconnect()
        except Exception as exc:
            logger.warning("mqtt_desconexion_error", error=str(exc))
        self._executor.shutdown(wait=True)
        self._volcador_consumo.detener()
