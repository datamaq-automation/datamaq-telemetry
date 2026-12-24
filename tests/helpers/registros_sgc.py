"""tests/helpers/registros_sgc.py — Datos ficticios completos de FR-15 y FR-17, por versión (#260, #332)."""

from typing import Any

HUELLA = "a" * 64

_COMUNES_ANTERIORES: dict[str, Any] = {
    "trabajo": "Puesta en marcha de prueba",
    "fecha_trabajo": "2026-12-22",
    "intervinientes": "Técnica de prueba",
    "mac": "AA:BB:CC:DD:EE:01",
    "firmware": "V0.0.1",
    "analisis_riesgo_fr14": "si",
    "fotos_url": "https://drive.google.com/drive/folders/ejemplo",
    "puerto_8883_probado": True,
    "sistemas_confirmo": True,
    "sistemas_confirmo_quien": "Área de sistemas",
    "sistemas_confirmo_fecha": "2026-12-20",
    "online_red_definitiva": True,
    "online_red_definitiva_verifico": "Técnica de prueba",
    "online_red_definitiva_en": "2026-12-22T15:00:00-03:00",
    "acceso_temporal": "no_se_uso",
    "umbral_marcha_cargado": True,
}


def datos_fr15_v04() -> dict[str, Any]:
    return {
        **_COMUNES_ANTERIORES,
        "entrada_usada": "P1",
        "entrada_cuenta": "Unidades terminadas",
        "unidad_por_pulso": "1 unidad",
        "diagrama_respaldado": True,
        "diagrama_ubicacion": "Carpeta de la obra",
        "diagrama_sha256": HUELLA,
        "conexion_anterior_anotada": True,
        "vuelta_atras_confirmada": True,
        "alta_verificada": True,
        "red_configurada": "UTP principal y WiFi de respaldo",
        "ntp": "pool.ntp.org",
        "conmutacion_automatica": "no",
        "zona_y_formato_hora": "UTC+00:00, ISO 8601",
        "broker_puerto_tls": "mqtt.example, 8883, TLS",
        "cambios_diagrama": "ninguno",
        "diagrama_verificado": True,
        "conteo_inicio": "2026-12-22T10:00:00-03:00",
        "conteo_fin": "2026-12-22T11:00:00-03:00",
        "conteo_a": 500,
        "conteo_b": 505,
        "reinicio_inicio": "2026-12-22T11:10:00-03:00",
        "reinicio_fin": "2026-12-22T11:20:00-03:00",
        "reinicio_a": 40,
        "reinicio_b": 40,
        "medio_independiente": "Conteo manual",
        "llega_trafico": True,
        "hora_correcta": True,
        "conteo_en_tolerancia": True,
        "envia_por_red_planta": True,
        "online_por_cable": True,
        "online_por_cable_en": "2026-12-22T15:05:00-03:00",
        "online_por_wifi": False,
        "online_cable_reconectado": True,
        "vinculado_a_maquina": True,
    }


def datos_fr17_v07() -> dict[str, Any]:
    return {
        **_COMUNES_ANTERIORES,
        "punto_medicion": "Línea de prueba",
        "ti_relacion": "200/5",
        "ti_clase": "0,5",
        "conexion": "Trifásica",
        "perfil_anterior_anotado": True,
        "perfil_anterior_lugar": "Libreta de campo",
        "alta_simulada": True,
        "alta_simulada_resultado": "Correcto",
        "alta_aplicada": True,
        "alta_aplicada_fecha": "2026-12-22",
        "perfil_cargado": "Broker de prueba, 8883, TLS",
        "armonicos_habilitados": True,
        "red_equipo": "Red de planta",
        "primer_dato": True,
        "primer_dato_en": "2026-12-22T14:00:00-03:00",
        "equipo_online": True,
        "sin_alerta_comunicacion": True,
        "p_detenida_w": 100,
        "p_andando_w": 1100.0,
        "umbral_marcha_w": 400,
        "umbral_reemplazado": True,
        "umbral_reemplazado_fecha": "2026-12-22",
        "umbral_reemplazado_quien": "Técnica de prueba",
        "validacion_medicion": "pendiente",
        "recibe_armonicos": True,
        "reconexiones_menos_de_3": True,
    }


def _sin(datos: dict[str, Any], *claves: str) -> dict[str, Any]:
    return {k: v for k, v in datos.items() if k not in claves}


_COMUNES: dict[str, Any] = {
    "modelo": "Modelo de prueba",
    "garantia_comprobante": "Comprobante de prueba",
    "garantia_vencimiento": "2027-12-22",
    "sistemas_confirmo_alcance": True,
    "online_dos_datos": True,
    "online_dato_1_en": "2026-12-22T14:50:00-03:00",
    "online_dato_2_en": "2026-12-22T14:55:00-03:00",
    "online_verifico": "Técnica de prueba",
    "online_verificado_en": "2026-12-22T15:00:00-03:00",
}
_REEMPLAZADOS = (
    "puerto_8883_probado",
    "sistemas_confirmo",
    "online_red_definitiva",
    "online_red_definitiva_verifico",
    "online_red_definitiva_en",
    "umbral_marcha_cargado",
)


def datos_fr15() -> dict[str, Any]:
    """FR-15 0.11: el equipo queda sin respaldo por WiFi, que no impide liberar."""
    anteriores = _sin(
        datos_fr15_v04(),
        *_REEMPLAZADOS,
        "online_por_cable",
        "online_por_cable_en",
        "online_por_wifi",
        "online_cable_reconectado",
    )
    return {
        **anteriores,
        **_COMUNES,
        "red_probada_cable": True,
        "red_probada_wifi": False,
        "desvio_hora_s": 2,
        "contrasena_panel": "si",
        "p1_sube_contador": True,
        "p1_contador_id": 101,
        "wifi_dato_posterior": False,
        "cable_reconectado_dato": True,
        "umbral_marcha": "si",
    }


def datos_fr17() -> dict[str, Any]:
    """FR-17 0.17, con la validación y la secuencia de fases pendientes, que no impiden liberar."""
    return {
        **_sin(datos_fr17_v07(), *_REEMPLAZADOS, "sin_alerta_comunicacion"),
        **_COMUNES,
        "red_probada": True,
        "armonicos_opcion": "Opción de prueba",
        "contrasena_panel_probada": True,
        "online_a_los_15_min": True,
        "polaridad_ti": "ok",
        "secuencia_fases": "pendiente",
        "reconexiones_desde": "2026-12-22T13:50:00-03:00",
        "reconexiones_cantidad": 0,
        "reconexiones_quien": "Técnica de prueba",
    }
