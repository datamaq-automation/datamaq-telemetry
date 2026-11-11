"""src/infrastructure/tuya/tuya_publisher.py."""

import json

import paho.mqtt.client as mqtt

from src.domain.notificaciones.entities import ActuadorIoT
from src.domain.notificaciones.ports import PublicadorAlarmaPort
from src.infrastructure.settings.config import get_settings
from src.infrastructure.settings.logger import get_logger

logger = get_logger("tuya_publisher")


class TuyaPublisher(PublicadorAlarmaPort):
    """Publicador de comandos MQTT al dispositivo GF-SMBOX-PLUS y actuadores Tuya."""

    TOPIC_CONTROL = "/control/tuya/smbox"
    DEVICE_ID = "eb9195f0784612c29cy6dd"

    def __init__(self, mqtt_client: mqtt.Client | None = None) -> None:
        """Inicializa el publicador.

        Args:
            mqtt_client: Cliente MQTT existente. Si es None, crea uno nuevo.
        """
        self.settings = get_settings()
        if mqtt_client is None:
            self.client = self._crear_cliente()
        else:
            self.client = mqtt_client

    def _crear_cliente(self) -> mqtt.Client:
        """Crea un cliente MQTT configurado."""
        from paho.mqtt.enums import CallbackAPIVersion

        client = mqtt.Client(
            CallbackAPIVersion.VERSION2,
            client_id=f"{self.settings.MQTT_CLIENT_ID}_tuya_publisher",
        )
        if self.settings.MQTT_USERNAME and self.settings.MQTT_PASSWORD:
            client.username_pw_set(self.settings.MQTT_USERNAME, self.settings.MQTT_PASSWORD)

        if self.settings.MQTT_TLS_ENABLED:
            if self.settings.MQTT_TLS_CERTFILE and self.settings.MQTT_TLS_KEYFILE:
                client.tls_set(
                    ca_certs=self.settings.MQTT_TLS_CA_CERTS,
                    certfile=self.settings.MQTT_TLS_CERTFILE,
                    keyfile=self.settings.MQTT_TLS_KEYFILE,
                )
            else:
                client.tls_set(ca_certs=self.settings.MQTT_TLS_CA_CERTS)

        return client

    def _asegurar_conexion(self) -> None:
        """Garantiza que el cliente MQTT esté conectado."""
        if not self.client.is_connected():
            self.client.connect(
                self.settings.MQTT_BROKER_HOST,
                self.settings.MQTT_BROKER_PORT,
                keepalive=60,
            )
            self.client.loop_start()

    async def publicar_alarma_sonora(self, activar: bool, device_id: str | None = None) -> bool:
        """Publica comando para activar/desactivar alarma sonora.

        Args:
            activar: True para activar alarma, False para desactivar.
            device_id: ID Tuya opcional.

        Returns:
            True si la publicación fue exitosa.
        """
        target_id = device_id or self.DEVICE_ID
        comando = "alarma_sonora_on" if activar else "alarma_sonora_off"
        payload = {"comando": comando, "accion": comando, "device_id": target_id}

        try:
            self._asegurar_conexion()
            result = self.client.publish(self.TOPIC_CONTROL, json.dumps(payload), qos=1)
            if result.rc == 0:
                logger.info(f"Comando publicado: {comando} (device={target_id})")
                return True
            else:
                logger.error(f"Error al publicar comando: {result.rc}")
                return False
        except Exception as e:
            logger.error(f"Excepción al publicar comando: {e}")
            return False

    async def publicar_comando_actuador(
        self,
        actuador: ActuadorIoT,
        accion: str,
        duracion_segundos: int | None = None,
    ) -> bool:
        """Publica un comando específico hacia el actuador IoT.

        Args:
            actuador: Entidad ActuadorIoT destinatario.
            accion: Acción a realizar (ACTIVAR, DESACTIVAR, PULSO, ON, OFF).
            duracion_segundos: Duración opcional de la actuación.

        Returns:
            True si la publicación fue exitosa.
        """
        accion_normalizada = accion.strip().upper()
        es_on = accion_normalizada in ("ACTIVAR", "ON", "ALARMA_SONORA_ON")
        comando_tuya = "alarma_sonora_on" if es_on else "alarma_sonora_off"

        payload = {
            "comando": comando_tuya,
            "accion": accion_normalizada.lower(),
            "device_id": actuador.tuya_device_id,
            "local_key": actuador.local_key,
            "ip": actuador.ip_lan,
            "ip_lan": actuador.ip_lan,
            "protocol_version": actuador.protocol_version,
            "canal_dp": actuador.canal_dp,
            "duracion_segundos": duracion_segundos or actuador.duracion_pulso_segundos,
            "planta_id": actuador.planta_id,
            "organizacion_id": actuador.organizacion_id,
        }

        try:
            self._asegurar_conexion()
            # Publicar en tópico global de control (compatible con bridge actual)
            res1 = self.client.publish(self.TOPIC_CONTROL, json.dumps(payload), qos=1)
            # Y en tópico granular específico
            topic_especifico = f"m/actuadores/{actuador.planta_id}/{actuador.tuya_device_id}/command"
            self.client.publish(topic_especifico, json.dumps(payload), qos=1)

            if res1.rc == 0:
                logger.info(
                    f"Comando actuador enviado: {accion_normalizada} (id={actuador.id}, tuya_dev={actuador.tuya_device_id})"
                )
                return True
            else:
                logger.error(f"Error al publicar comando actuador: {res1.rc}")
                return False
        except Exception as e:
            logger.error(f"Excepción al publicar comando actuador: {e}")
            return False
