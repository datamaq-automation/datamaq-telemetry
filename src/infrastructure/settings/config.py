"""src/infrastructure/settings/config.py."""

import logging
import os
import secrets
from functools import lru_cache
from typing import Any, Literal

from pydantic import ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.domain.oauth.services import URIS_REDIRECT_CLAUDE_POR_DEFECTO
from src.infrastructure.settings.automate import AjustesAutomate


class ConfiguracionInvalidaError(ValueError):
    """La configuración del entorno no es válida.

    Nombra los campos con problema y el motivo, pero nunca sus valores: el valor de una variable
    puede ser un secreto y no debe aparecer en la excepción ni en los logs.
    """

    def __init__(self, problemas: list[str]) -> None:
        self.problemas = tuple(problemas)
        super().__init__("configuración inválida: " + "; ".join(problemas))


def _describir_error(error: Any) -> str:
    campo = ".".join(str(parte) for parte in error["loc"]) or "(configuración)"
    return f"{campo}: {error['msg']}"


class Settings(AjustesAutomate, BaseSettings):
    # Database
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 3306
    DB_USER: str = "root"
    DB_PASSWORD: str = ""
    DB_NAME: str = "datamaq_telemetry"
    DB_POOL_SIZE: int = 4
    DB_MAX_OVERFLOW: int = 8

    # Topología (#330)
    TOPOLOGIA_BACKEND: Literal["yaml", "mysql"] = "yaml"

    # MQTT
    MQTT_BROKER_HOST: str = "127.0.0.1"
    MQTT_BROKER_PORT: int = 8883
    MQTT_USERNAME: str = ""
    MQTT_PASSWORD: str = ""
    MQTT_CLIENT_ID: str = "datamaq-telemetry-backend"
    MQTT_TOPIC_PREFIX: str = "m/wifi/#,auto24v4m/#"
    MQTT_TLS_ENABLED: bool = False
    MQTT_TLS_CA_CERTS: str = ""
    MQTT_TLS_CERTFILE: str = ""
    MQTT_TLS_KEYFILE: str = ""
    MQTT_MAX_PAYLOAD_BYTES: int = 65536
    # Auto-registro de dispositivos en broker MQTT (#120 - A24).
    # ADVERTENCIA: En entornos de producción, mantenerlo en True permite que cualquier dispositivo
    # desconocido que publique en el broker se auto-registre sin planta asignada (dispositivo huérfano).
    # Se recomienda desactivar (False) en entornos productivos cerrados una vez aprovisionados los medidores.
    MQTT_AUTO_REGISTER_DEVICES: bool = True
    # Sin datos durante este lapso, un dispositivo activo pasa a OFFLINE (#19). 3 x el intervalo normal de 300 s,
    # para no oscilar ONLINE/OFFLINE con un mensaje demorado.
    DISPOSITIVO_OFFLINE_TIMEOUT_S: int = 900
    # Abre además la alerta PÉRDIDA_COMUNICACIÓN. Apagada hasta que el dueño apruebe su texto y su activación.
    DISPOSITIVO_OFFLINE_ALERTA_HABILITADA: bool = False
    # Sin comunicación durante este lapso, se abre esa alerta y se avisa por correo, una vez por gateway (#323).
    DISPOSITIVO_OFFLINE_ALERTA_TIMEOUT_S: int = 7200
    # Fallback OCR de `/api/v1/facturas/parsear-pdf` para PDF escaneados (#197). Apagado por defecto: con False un PDF
    # sin texto nativo responde como siempre (422). Para encenderlo hace falta Tesseract con el idioma `spa` instalado
    # en el servidor; sin él cada PDF escaneado responde 503. No se activa en producción hasta validarlo con facturas reales.
    OCR_FALLBACK_HABILITADO: bool = False
    # Tope de OCR simultáneos en este proceso. Al alcanzarlo, el siguiente PDF escaneado se rechaza al instante con 503
    # (sin cola): cada OCR rasteriza hasta 5 páginas y lanza Tesseract, así que acota CPU y memoria.
    OCR_MAX_CONCURRENTES: int = 2
    # Alarma sonora Tuya (#108): planta cuya potencia controla el bucle de publicación on/off del lifespan.
    # None = bucle apagado (decisión 2026-10-31: la alarma queda apagada en el release).
    ALARMA_TUYA_PLANTA_ID: str | None = None
    ALARMA_TUYA_INTERVALO_S: float = 10.0
    # Ingesta MQTT. En dev se apaga con false: el listener no se crea ni se conecta.
    MQTT_HABILITADO: bool = True
    # Réplica de solo lectura (develop/api-dev, decisión 2026-10-29): sin persistir ni publicar comandos.
    MQTT_COMANDOS_HABILITADOS: bool = True
    INGESTA_PERSISTENCIA_HABILITADA: bool = True
    API_SOLO_LECTURA: bool = False
    API_SOLO_LECTURA_EXCEPCIONES: str = ""
    # Roles con visibilidad de todas las organizaciones, además de superadmin. Solo api-dev (decisión 2026-10-29).
    ROLES_ACCESO_GLOBAL_EXTRA: str = ""
    # 403 en facturas y costos, y respuestas sin importes, para quien no tenga `costos:leer` (Issue #318). Encender
    # recién después de asignar los gerentes: hoy todos los clientes son operador (docs/roles-y-costos.md).
    COSTOS_BLOQUEADOS_A_OPERADOR: bool = False
    MQTT_CLEAN_SESSION: bool = False
    MQTT_RECONNECT_MIN_DELAY_SEG: int = 1
    MQTT_RECONNECT_MAX_DELAY_SEG: int = 60
    MQTT_DEDUP_VENTANA_SEGUNDOS: int = 120
    MQTT_WORKER_MAX_THREADS: int = 2
    MQTT_LOG_LEVEL: str = "WARNING"
    # Buffer de resiliencia MQTT ante caídas de BD (#60)
    MQTT_BUFFER_MAX_SIZE: int = 1000
    MQTT_RETRY_BACKOFF_BASE_S: float = 2.0
    MQTT_RETRY_BACKOFF_MAX_S: float = 60.0

    # API
    API_HOST: str = "127.0.0.1"
    API_PORT: int = 8885
    API_SECRET_KEY: str = ""
    API_SECRET_KEY_ANTERIOR: str = ""
    # Clave HMAC de los OTP de cambio de contraseña. Dedicada: no reutilizar API_SECRET_KEY.
    OTP_HMAC_KEY: str = ""
    AUTH_TOKEN_EXPIRA_MINUTOS: int = 120
    AUTH_REQUIRED: bool = True
    AUTH_COOKIE_NOMBRE: str = "datamaq_token"
    AUTH_COOKIE_HTTPONLY: bool = True
    AUTH_COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "strict"
    APP_ENV: Literal["development", "production", "test"] = "production"
    API_EXPOSE_DOCS: bool | None = None
    OBSERVABILITY_TOKEN: str | None = None
    DEBUG: bool | None = None
    CORS_ORIGINS: str | None = None
    CSP_HEADER: str = ""
    # Contraseña inicial para nuevos usuarios (obligatoria en entorno, sin valor por defecto).
    DEFAULT_USER_PASSWORD: str = ""
    # Lista cerrada de redirect_uris del cliente OAuth de Claude (separadas por coma). Vacía: nadie puede conectar Claude.
    OAUTH_CLAUDE_REDIRECT_URIS: str = ",".join(URIS_REDIRECT_CLAUDE_POR_DEFECTO)

    # Rate limiting de login
    LOGIN_MAX_INTENTOS: int = 5
    LOGIN_VENTANA_SEGUNDOS: int = 300

    # Rate limiting 404 para mitigación de escaneos y sondas externas
    RATE_LIMIT_404_MAX_INTENTOS: int = 30
    RATE_LIMIT_404_VENTANA_SEGUNDOS: int = 60

    # Límite de tamaño de payload HTTP (Control A.8.26 Anti-DoS)
    MAX_PAYLOAD_BYTES_GENERAL: int = 2 * 1024 * 1024  # 2 MB general
    MAX_PAYLOAD_BYTES_FACTURAS: int = 10 * 1024 * 1024  # 10 MB facturas/archivos
    # Almacenamiento de binarios y PDFs de facturas fuera de git (#331)
    DIR_ALMACENAMIENTO_FACTURAS: str = "/var/data/facturas"

    # SMTP / Email de recuperación
    SMTP_HOST: str = "127.0.0.1"
    SMTP_PORT: int = 25
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_TLS: bool = True
    SMTP_FROM: str = "no-reply@datamaq.com.ar"

    FRONTEND_URL: str = "https://app.datamaq.com.ar"
    API_BASE_URL: str = ""
    APP_BASE_URL: str = ""
    RECUPERACION_TOKEN_EXPIRA_MINUTOS: int = 15

    # Notificaciones de Alertas Críticas por Email
    ALERTAS_EMAIL_HABILITADAS: bool = True
    # Destinatarios internos de operaciones Datamaq para alertas críticas globales (nunca correos de clientes; A19/#477)
    ALERTAS_EMAIL_DESTINATARIOS: str = ""
    """Lista global de destinatarios de correo (separados por coma) para alertas críticas.

    Canal de uso estricto y exclusivo para la guardia técnica interna / NOC de DataMaq.
    Queda expresamente prohibido su uso para correos de clientes, tenants u organizaciones
    externas, debiendo canalizarse las notificaciones a clientes mediante canales dedicados por tenant.
    """
    ALERTAS_OFFLINE_DESTINATARIOS: str = ""
    """Destinatarios internos (separados por coma) para avisos de corte/recuperación de comunicación (#19)."""
    ASISTENCIA_EMAIL_DESTINATARIOS: str = ""
    """Destinatarios internos (separados por coma) del aviso de casos de asistencia (#321). Vacío: no se avisa."""
    # Bandeja API de Chatwoot desde donde se contestan los casos (#325). El identificador es una credencial.
    ASISTENCIA_CHATWOOT_URL: str = ""
    ASISTENCIA_CHATWOOT_INBOX: str = ""
    ALERTAS_EMAIL_COOLDOWN_MINUTOS: int = 30

    # Logging
    LOG_FORMAT: str | None = None  # "console" (clean CLI) o "json" (VPS production)
    LOG_LEVEL: str | None = None

    # Energy-ML (descubrimiento de cargas)
    ENERGY_ML_URL: str = "http://127.0.0.1:8100"
    ENERGY_ML_TIMEOUT_S: int = 120

    # Build info (#79)
    BUILD_INFO_PATH: str = "build_info.json"
    # AGPL §13: dónde se ofrece el código a quien usa el servicio. Quien lo modifique pone acá su repositorio.
    CODIGO_FUENTE_URL: str = "https://github.com/datamaq-automation/datamaq-telemetry"

    # Autenticación entre servicios (cabecera X-Service-Token)
    DATAMAQ_INTERNAL_SERVICE_TOKEN: str = ""

    model_config = SettingsConfigDict(
        env_file=os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), ".env"
        ),
        env_file_encoding="utf-8",
        extra="ignore",
        # Sin esto, un error de validación incluye el diccionario de entrada: cualquier secreto del
        # entorno (contraseñas, claves) aparecería en la excepción y en los logs. Con esto, el error
        # nombra solo los campos con problema.
        hide_input_in_errors=True,
    )

    def __init__(self, **datos: Any) -> None:
        try:
            super().__init__(**datos)
        except ValidationError as exc:
            problemas = [_describir_error(error) for error in exc.errors(include_url=False)]
        else:
            return
        # Se levanta fuera del `except`: así la excepción de Pydantic, con los valores de entrada,
        # no queda encadenada a la que sale de acá.
        raise ConfiguracionInvalidaError(problemas) from None

    @field_validator("MQTT_TOPIC_PREFIX")
    @classmethod
    def validar_topic_prefix(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("MQTT_TOPIC_PREFIX no puede estar vacío")
        if any(c.isspace() for c in v):
            raise ValueError("MQTT_TOPIC_PREFIX no puede contener espacios")
        subtopicos = [s.strip() for s in v.split(",") if s.strip()]
        for subt in subtopicos:
            niveles = subt.split("/")
            for i, nivel in enumerate(niveles):
                if "#" in nivel:
                    if nivel != "#" or i != len(niveles) - 1:
                        raise ValueError("'#' debe ser el último nivel completo del filtro MQTT")
                elif "+" in nivel and nivel != "+":
                    raise ValueError("'+' debe ocupar un nivel completo del filtro MQTT")
            if "#" not in subt and "+" not in subt:
                raise ValueError("MQTT_TOPIC_PREFIX debe contener al menos un comodín (+ o #)")
        return v

    @field_validator("OCR_MAX_CONCURRENTES")
    @classmethod
    def validar_ocr_max_concurrentes(cls, v: int) -> int:
        if v < 1:
            raise ValueError("OCR_MAX_CONCURRENTES debe ser al menos 1")
        return v

    @model_validator(mode="after")
    def validar_modo_y_postura(self) -> "Settings":
        if not self.DEFAULT_USER_PASSWORD or not self.DEFAULT_USER_PASSWORD.strip():
            raise ValueError("DEFAULT_USER_PASSWORD debe definirse en el entorno y no puede estar vacía")

        # Derivación del perfil efectivo (solo campos no especificados, sentinel None)
        if self.DEBUG is None:
            object.__setattr__(self, "DEBUG", self.APP_ENV != "production")
        if self.DEBUG and self.APP_ENV == "production":
            object.__setattr__(self, "APP_ENV", "development")
        es_produccion = self.APP_ENV == "production"
        if es_produccion and self.ROLES_ACCESO_GLOBAL_EXTRA.strip():
            raise ValueError("ROLES_ACCESO_GLOBAL_EXTRA no puede usarse en producción")

        if self.API_EXPOSE_DOCS is None:
            object.__setattr__(self, "API_EXPOSE_DOCS", self.APP_ENV == "development")
        if self.CORS_ORIGINS is None:
            object.__setattr__(self, "CORS_ORIGINS", "" if es_produccion else "http://localhost:5173")
        if self.LOG_FORMAT is None:
            object.__setattr__(self, "LOG_FORMAT", "json" if es_produccion else "console")
        if self.LOG_LEVEL is None:
            object.__setattr__(self, "LOG_LEVEL", "INFO" if es_produccion else "DEBUG")

        # Postura de seguridad (sobre DEBUG ya derivado)
        if not self.DEBUG:
            if not self.AUTH_REQUIRED:
                raise ValueError("AUTH_REQUIRED debe ser True en producción")
            if not self.API_SECRET_KEY or self.API_SECRET_KEY == "dev-secret-key-datamaq":  # noqa: S105  # valida rechazo de clave de desarrollo en producción
                raise ValueError("API_SECRET_KEY debe ser una clave fuerte en producción")
            if len(self.API_SECRET_KEY) < 16:
                raise ValueError("API_SECRET_KEY debe tener al menos 16 caracteres en producción")
            if not self.DB_PASSWORD or len(self.DB_PASSWORD) < 8:
                raise ValueError("DB_PASSWORD debe tener al menos 8 caracteres en producción")
            if (self.CORS_ORIGINS or "").strip() == "*":
                raise ValueError("CORS_ORIGINS no puede ser '*' en producción")
            # No aborta: la API levanta y el cambio de contraseña responde 503 hasta cargar la clave.
            if not self.otp_hmac_configurada:
                logging.getLogger("settings").critical(
                    "OTP_HMAC_KEY ausente, corta o igual a API_SECRET_KEY: el cambio de contraseña "
                    "responde 503 hasta cargar una clave de al menos 16 caracteres distinta de API_SECRET_KEY"
                )
        elif not self.API_SECRET_KEY:
            object.__setattr__(self, "API_SECRET_KEY", secrets.token_urlsafe(32))
        # Solo desarrollo/test: en producción nunca se genera una clave (quedaría "configurada" con un
        # valor distinto en cada reinicio). Los OTP con clave efímera no sobreviven a un reinicio.
        if self.DEBUG and not self.OTP_HMAC_KEY:
            object.__setattr__(self, "OTP_HMAC_KEY", secrets.token_urlsafe(32))
        return self

    @property
    def database_url(self) -> str:
        pwd = f":{self.DB_PASSWORD}" if self.DB_PASSWORD else ""
        return f"mysql+pymysql://{self.DB_USER}{pwd}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?charset=utf8mb4"

    @property
    def oauth_claude_redirect_uris(self) -> tuple[str, ...]:
        return tuple(u.strip() for u in self.OAUTH_CLAUDE_REDIRECT_URIS.split(",") if u.strip())

    @property
    def otp_hmac_configurada(self) -> bool:
        """True si la clave OTP es usable: >=16 caracteres y distinta de API_SECRET_KEY."""
        return len(self.OTP_HMAC_KEY) >= 16 and self.OTP_HMAC_KEY != self.API_SECRET_KEY

    @property
    def asistencia_responde(self) -> bool:
        """Si el cliente puede escribir en sus casos. Si falta un dato de Chatwoot, no."""
        return bool(self.ASISTENCIA_CHATWOOT_URL.strip() and self.ASISTENCIA_CHATWOOT_INBOX.strip())

    @property
    def auth_cookie_secure(self) -> bool:
        return not self.DEBUG

    @property
    def auth_cookie_max_age(self) -> int:
        return self.AUTH_TOKEN_EXPIRA_MINUTOS * 60

    @property
    def topic_prefixes(self) -> list[str]:
        return [p.strip() for p in self.MQTT_TOPIC_PREFIX.split(",") if p.strip()]

    @property
    def ruta_build_info(self) -> str:
        if os.path.isabs(self.BUILD_INFO_PATH):
            return self.BUILD_INFO_PATH
        raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        return os.path.join(raiz, self.BUILD_INFO_PATH)

    @property
    def ruta_almacenamiento_facturas(self) -> str:
        """Ruta absoluta del directorio persistente para PDFs de facturas (#331)."""
        if os.path.isabs(self.DIR_ALMACENAMIENTO_FACTURAS):
            return self.DIR_ALMACENAMIENTO_FACTURAS
        raiz = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        return os.path.join(raiz, self.DIR_ALMACENAMIENTO_FACTURAS)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
