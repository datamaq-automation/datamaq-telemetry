"""src/domain/sgc/plantillas_registros.py — Campos de FR-15 (Automate) y FR-17 (SmartPlus) del SGC (#260).

Transcripción de las plantillas de `datamaq-sgc`. Un cambio de plantilla se agrega como versión nueva, sin tocar las
anteriores: cada registro se valida siempre con la versión con la que se creó.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class TipoRegistroSgc(str, Enum):
    FR_15 = "FR-15"
    FR_17 = "FR-17"


class TipoCampo(str, Enum):
    TEXTO = "TEXTO"
    CONTROL = "CONTROL"
    ENTERO = "ENTERO"
    NUMERO = "NUMERO"
    FECHA = "FECHA"
    FECHA_HORA = "FECHA_HORA"
    OPCION = "OPCION"
    MAC = "MAC"
    SHA256 = "SHA256"
    ENLACE_DRIVE = "ENLACE_DRIVE"


class Exigencia(str, Enum):
    """Qué se le pide al campo para liberar el registro."""

    OPCIONAL = "OPCIONAL"
    INFORMADO = "INFORMADO"
    CUMPLIDO = "CUMPLIDO"  # Casilla marcada: `false` no alcanza.


@dataclass(frozen=True)
class CampoPlantilla:
    clave: str
    seccion: str
    etiqueta: str
    tipo: TipoCampo
    exigencia: Exigencia = Exigencia.INFORMADO
    opciones: tuple[str, ...] = ()
    opciones_que_bloquean: tuple[str, ...] = ()


@dataclass(frozen=True)
class PlantillaRegistro:
    tipo: TipoRegistroSgc
    version: str
    titulo: str
    campos: tuple[CampoPlantilla, ...]

    def campo(self, clave: str) -> CampoPlantilla | None:
        return next((c for c in self.campos if c.clave == clave), None)


_OPCIONAL = Exigencia.OPCIONAL
_IDENTIFICACION = "1. Identificación"
_ANTES = "2. Antes de cambiar"
_COMO_QUEDO = "3. Cómo quedó"
_CONTEO = "4. Validación del conteo"
_VERIFICACION = "4. Verificación en telemetría"
_RETIRO = "4b. Punto de control antes de retirarse"
_CIERRE = "5. Cierre"


def _control(clave: str, seccion: str, etiqueta: str) -> CampoPlantilla:
    return CampoPlantilla(clave, seccion, etiqueta, TipoCampo.CONTROL, Exigencia.CUMPLIDO)


def _texto(clave: str, seccion: str, etiqueta: str, exigencia: Exigencia = Exigencia.INFORMADO) -> CampoPlantilla:
    return CampoPlantilla(clave, seccion, etiqueta, TipoCampo.TEXTO, exigencia)


_COMUNES_IDENTIFICACION = (
    _texto("trabajo", _IDENTIFICACION, "Trabajo"),
    CampoPlantilla("fecha_trabajo", _IDENTIFICACION, "Fecha del trabajo", TipoCampo.FECHA),
    _texto("intervinientes", _IDENTIFICACION, "Quiénes intervienen"),
    CampoPlantilla("mac", _IDENTIFICACION, "MAC del equipo", TipoCampo.MAC),
    _texto("firmware", _IDENTIFICACION, "Firmware"),
    CampoPlantilla(
        "analisis_riesgo_fr14", _IDENTIFICACION, "FR-14 hecha", TipoCampo.OPCION, opciones=("si", "no_corresponde")
    ),
    CampoPlantilla("fotos_url", _IDENTIFICACION, "Enlace a las fotos (Google Drive)", TipoCampo.ENLACE_DRIVE),
)

_COMUNES_ANTES = (
    _control("puerto_8883_probado", _ANTES, "Puerto 8883 probado desde la red del equipo"),
    _control("sistemas_confirmo", _ANTES, "Confirmación por escrito del área de sistemas del cliente"),
    _texto("sistemas_confirmo_quien", _ANTES, "Quién confirmó en el área de sistemas"),
    CampoPlantilla("sistemas_confirmo_fecha", _ANTES, "Cuándo confirmó el área de sistemas", TipoCampo.FECHA),
)

_COMUNES_RETIRO = (
    _control(
        "online_red_definitiva",
        _RETIRO,
        "ONLINE en telemetría con un dato de los últimos 5 minutos, por la red definitiva",
    ),
    _texto("online_red_definitiva_verifico", _RETIRO, "Quién verificó que quedó ONLINE por la red definitiva"),
    CampoPlantilla("online_red_definitiva_en", _RETIRO, "Fecha y hora de la verificación ONLINE", TipoCampo.FECHA_HORA),
    CampoPlantilla(
        "acceso_temporal",
        _RETIRO,
        "Punto de acceso temporal pasado a la red definitiva",
        TipoCampo.OPCION,
        opciones=("no_se_uso", "si", "no"),
        opciones_que_bloquean=("no",),
    ),
    _control("umbral_marcha_cargado", _RETIRO, "Umbral de marcha medido y cargado"),
)

# La recepción no bloquea: sin respuesta del cliente «queda pendiente» (decisión del dueño, 2026-12-11).
_COMUNES_CIERRE = (
    _texto("no_conformidades", _CIERRE, "No conformidades (FR-01)", _OPCIONAL),
    _texto("recibio_puesto", _CIERRE, "Puesto del responsable de planta que recibió", _OPCIONAL),
    _texto("recibio_nombre", _CIERRE, "Nombre de quien recibió", _OPCIONAL),
    CampoPlantilla("recibio_en", _CIERRE, "Fecha de la recepción", TipoCampo.FECHA, _OPCIONAL),
    CampoPlantilla("correo_enviado_en", _CIERRE, "Correo con el resultado enviado", TipoCampo.FECHA, _OPCIONAL),
    CampoPlantilla("correo_respondido_en", _CIERRE, "Respuesta al correo recibida", TipoCampo.FECHA, _OPCIONAL),
)

FR_15_V04 = PlantillaRegistro(
    tipo=TipoRegistroSgc.FR_15,
    version="0.4",
    titulo="Registro de puesta en marcha y validación del Automate 24V-4M",
    campos=(
        *_COMUNES_IDENTIFICACION,
        _texto("entrada_usada", _IDENTIFICACION, "Entrada usada"),
        _texto("entrada_cuenta", _IDENTIFICACION, "Qué cuenta la entrada"),
        _texto("unidad_por_pulso", _IDENTIFICACION, "Unidad por pulso"),
        *_COMUNES_ANTES,
        _control("diagrama_respaldado", _ANTES, "Diagrama respaldado"),
        _texto("diagrama_ubicacion", _ANTES, "Lugar del respaldo del diagrama"),
        CampoPlantilla("diagrama_sha256", _ANTES, "Huella SHA-256 del respaldo del diagrama", TipoCampo.SHA256),
        _control("conexion_anterior_anotada", _ANTES, "Anotados conexión, broker, puerto, seguridad, tópicos y hora"),
        _texto("conexion_anterior", _ANTES, "Conexión anterior, sin claves", _OPCIONAL),
        _control("vuelta_atras_confirmada", _ANTES, "Forma de volver atrás confirmada"),
        _control("alta_verificada", _ANTES, "Alta verificada antes de apuntar"),
        _texto("red_configurada", _COMO_QUEDO, "Red: cable UTP (principal) y WiFi de la planta (respaldo)"),
        _texto("ntp", _COMO_QUEDO, "NTP"),
        CampoPlantilla(
            "conmutacion_automatica",
            _COMO_QUEDO,
            "Conmutación automática de cable a WiFi",
            TipoCampo.OPCION,
            opciones=("si", "no"),
        ),
        _texto("zona_y_formato_hora", _COMO_QUEDO, "Zona del equipo y formato de hora recibido"),
        _texto("broker_puerto_tls", _COMO_QUEDO, "Broker, puerto y TLS"),
        _texto("cambios_diagrama", _COMO_QUEDO, "Cambios al diagrama (ninguno / cuáles)"),
        _control("diagrama_verificado", _COMO_QUEDO, "Diagrama verificado igual al respaldo, salvo lo anotado"),
        CampoPlantilla("conteo_inicio", _CONTEO, "Producción: inicio", TipoCampo.FECHA_HORA),
        CampoPlantilla("conteo_fin", _CONTEO, "Producción: fin", TipoCampo.FECHA_HORA),
        CampoPlantilla("conteo_a", _CONTEO, "Producción: conteo independiente (A)", TipoCampo.ENTERO),
        CampoPlantilla("conteo_b", _CONTEO, "Producción: incremento registrado (B)", TipoCampo.ENTERO),
        CampoPlantilla("reinicio_inicio", _CONTEO, "Tras reinicio: inicio", TipoCampo.FECHA_HORA),
        CampoPlantilla("reinicio_fin", _CONTEO, "Tras reinicio: fin", TipoCampo.FECHA_HORA),
        CampoPlantilla("reinicio_a", _CONTEO, "Tras reinicio: conteo independiente (A)", TipoCampo.ENTERO),
        CampoPlantilla("reinicio_b", _CONTEO, "Tras reinicio: incremento registrado (B)", TipoCampo.ENTERO),
        _texto("medio_independiente", _CONTEO, "Medio independiente usado"),
        _control("llega_trafico", _CONTEO, "Llega tráfico"),
        _control("hora_correcta", _CONTEO, "Hora correcta"),
        _control("conteo_en_tolerancia", _CONTEO, "Conteo dentro de la tolerancia"),
        _control("envia_por_red_planta", _CONTEO, "Envía por la red de planta"),
        *_COMUNES_RETIRO,
        _control("online_por_cable", _RETIRO, "Con el cable conectado: ONLINE con dato de los últimos 5 minutos"),
        CampoPlantilla("online_por_cable_en", _RETIRO, "Fecha y hora de la prueba por cable", TipoCampo.FECHA_HORA),
        # PR-15, paso 9: hay que probarlo y anotarlo, pero que no conmute solo no bloquea.
        CampoPlantilla(
            "online_por_wifi", _RETIRO, "Con el cable desconectado: vuelve a ONLINE por WiFi", TipoCampo.CONTROL
        ),
        _control("online_cable_reconectado", _RETIRO, "Cable reconectado: vuelve a ONLINE"),
        _control("vinculado_a_maquina", _RETIRO, "Vinculado a la máquina en la base"),
        *_COMUNES_CIERRE,
    ),
)

MAGNITUDES_FR17: tuple[tuple[str, str], ...] = (
    ("tension_l1", "Tensión L1 (V)"),
    ("tension_l2", "Tensión L2 (V)"),
    ("tension_l3", "Tensión L3 (V)"),
    ("corriente_l1", "Corriente L1 (A)"),
    ("corriente_l2", "Corriente L2 (A)"),
    ("corriente_l3", "Corriente L3 (A)"),
    ("potencia_activa", "Potencia activa (W)"),
)
COLUMNAS_COMPARACION: tuple[tuple[str, str], ...] = (
    ("smartplus", "SmartPlus"),
    ("patron", "patrón"),
    ("exactitud", "suma de exactitudes"),
)

FR_17_V07 = PlantillaRegistro(
    tipo=TipoRegistroSgc.FR_17,
    version="0.7",
    titulo="Registro de puesta en marcha y validación del Powermeter SmartPlus",
    campos=(
        *_COMUNES_IDENTIFICACION,
        _texto("punto_medicion", _IDENTIFICACION, "Punto de medición (qué mide)"),
        _texto("ti_relacion", _IDENTIFICACION, "Relación de los transformadores de intensidad"),
        _texto("ti_clase", _IDENTIFICACION, "Clase de los transformadores de intensidad"),
        _texto("conexion", _IDENTIFICACION, "Conexión"),
        *_COMUNES_ANTES,
        _control("perfil_anterior_anotado", _ANTES, "Perfil anterior anotado sin guardar cambios"),
        _texto("perfil_anterior_lugar", _ANTES, "Lugar donde se anotó el perfil anterior"),
        _control("alta_simulada", _ANTES, "Alta simulada"),
        _texto("alta_simulada_resultado", _ANTES, "Resultado del alta simulada"),
        _control("alta_aplicada", _ANTES, "Alta con --aplicar confirmada por el dueño, antes de apuntar"),
        CampoPlantilla("alta_aplicada_fecha", _ANTES, "Fecha del alta con --aplicar", TipoCampo.FECHA),
        _texto("perfil_cargado", _COMO_QUEDO, "Perfil datamaq_server: broker, puerto, TLS, CA y usuario, sin la clave"),
        _control("armonicos_habilitados", _COMO_QUEDO, "Topic de armónicos habilitado"),
        _texto("red_equipo", _COMO_QUEDO, "Red del equipo"),
        _control("primer_dato", _VERIFICACION, "Llega el primer dato"),
        CampoPlantilla("primer_dato_en", _VERIFICACION, "Fecha y hora del primer dato", TipoCampo.FECHA_HORA),
        _control("equipo_online", _VERIFICACION, "El equipo pasa a ONLINE"),
        _control("sin_alerta_comunicacion", _VERIFICACION, "Sin alerta «Medidor sin comunicación» a los 15 minutos"),
        CampoPlantilla("p_detenida_w", _VERIFICACION, "Potencia con la línea detenida (W)", TipoCampo.NUMERO),
        CampoPlantilla("p_andando_w", _VERIFICACION, "Potencia con la línea andando (W)", TipoCampo.NUMERO),
        CampoPlantilla("umbral_marcha_w", _VERIFICACION, "Umbral de marcha cargado (W)", TipoCampo.NUMERO),
        _control("umbral_reemplazado", _VERIFICACION, "Umbral por defecto (100 W) reemplazado por el medido"),
        CampoPlantilla("umbral_reemplazado_fecha", _VERIFICACION, "Fecha del cambio de umbral", TipoCampo.FECHA),
        _texto("umbral_reemplazado_quien", _VERIFICACION, "Quién cambió el umbral"),
        *(
            CampoPlantilla(
                f"{magnitud}_{columna}",
                _VERIFICACION,
                f"{etiqueta_magnitud}: {etiqueta_columna}",
                TipoCampo.NUMERO,
                _OPCIONAL,
            )
            for magnitud, etiqueta_magnitud in MAGNITUDES_FR17
            for columna, etiqueta_columna in COLUMNAS_COMPARACION
        ),
        _texto("patron_instrumento", _VERIFICACION, "Patrón: instrumento y ficha FR-03", _OPCIONAL),
        CampoPlantilla(
            "validacion_medicion",
            _VERIFICACION,
            "Resultado de la validación de la medición",
            TipoCampo.OPCION,
            opciones=("aceptable", "no_aceptable", "pendiente"),
            opciones_que_bloquean=("no_aceptable",),
        ),
        _texto("captura_archivo", _VERIFICACION, "Anexo: archivo de la captura cifrado", _OPCIONAL),
        CampoPlantilla("captura_sha256", _VERIFICACION, "Anexo: SHA-256 de la captura", TipoCampo.SHA256, _OPCIONAL),
        _texto("captura_original_borrado", _VERIFICACION, "Anexo: quién y cuándo borró el original", _OPCIONAL),
        *_COMUNES_RETIRO,
        _control("recibe_armonicos", _RETIRO, "Se reciben armónicos"),
        _control("reconexiones_menos_de_3", _RETIRO, "Reconexiones en la primera hora (menos de 3)"),
        _texto("retiro_alta", _CIERRE, "Retiro del alta: fecha, quién y verificación", _OPCIONAL),
        *_COMUNES_CIERRE,
    ),
)

_PLANTILLAS: tuple[PlantillaRegistro, ...] = (FR_15_V04, FR_17_V07)
_VIGENTES: dict[TipoRegistroSgc, PlantillaRegistro] = {
    TipoRegistroSgc.FR_15: FR_15_V04,
    TipoRegistroSgc.FR_17: FR_17_V07,
}


def plantilla_vigente(tipo: TipoRegistroSgc) -> PlantillaRegistro:
    return _VIGENTES[tipo]


def plantilla_de_version(tipo: TipoRegistroSgc, version: str) -> PlantillaRegistro:
    for plantilla in _PLANTILLAS:
        if plantilla.tipo is tipo and plantilla.version == version:
            return plantilla
    raise ValueError(f"Plantilla {tipo.value} versión {version} desconocida")
