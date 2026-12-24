"""src/domain/sgc/validacion_registros.py — Validación de datos y criterios de liberación de FR-15 y FR-17 (#260)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

from src.domain.sgc.plantillas_registros import (
    COLUMNAS_COMPARACION,
    MAGNITUDES_FR17,
    CampoPlantilla,
    Exigencia,
    PlantillaRegistro,
    TipoCampo,
    TipoRegistroSgc,
)

MUESTRA_MINIMA_CONTEO = 500
TOLERANCIA_CONTEO_PCT = 1
LARGO_MAXIMO_TEXTO = 1000
FRACCION_UMBRAL_MARCHA = 0.3
REDONDEO_UMBRAL_W = 1.0
SEPARACION_MAXIMA_DATOS = timedelta(minutes=10)
ESPERA_MAXIMA_WIFI = timedelta(minutes=5)
DESVIO_MAXIMO_HORA_S = 5
RECONEXIONES_MAXIMAS = 2
# Admiten signo solo si la polaridad es «negativa explicada»: por ejemplo, con generación propia.
POTENCIAS_CON_SIGNO = frozenset({"p_detenida_w", "p_andando_w"})

_PATRON_MAC = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){5}")
_PATRON_SHA256 = re.compile(r"[0-9a-f]{64}")
# Red de contención, no un detector completo: la regla sigue siendo no anotar claves.
_PATRON_CLAVE = re.compile(
    r"(?:\b(?:clave|contraseña|contrasena|password|passwd|psk)\b\s*[:=]\s*\S)"
    r"|(?:-----BEGIN [A-Z ]*PRIVATE KEY)"
    r"|(?:://[^/\s:@]+:[^/\s@]+@)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProblemaRegistro:
    campo: str
    etiqueta: str
    motivo: str


def _error_texto(valor: Any) -> str | None:
    if not isinstance(valor, str) or not valor.strip():
        return "tiene que ser un texto no vacío"
    if len(valor) > LARGO_MAXIMO_TEXTO:
        return f"supera los {LARGO_MAXIMO_TEXTO} caracteres"
    if _PATRON_CLAVE.search(valor):
        return "parece contener una clave: las claves no se anotan en el registro"
    return None


def _error_numero(valor: Any, *, con_signo: bool = False) -> str | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        return "tiene que ser un número"
    return None if con_signo or valor >= 0 else "no puede ser negativo"


def _error_entero(valor: Any) -> str | None:
    if isinstance(valor, bool) or not isinstance(valor, int):
        return "tiene que ser un número entero"
    return None if valor >= 0 else "no puede ser negativo"


def _error_fecha(valor: Any) -> str | None:
    try:
        if isinstance(valor, str) and date.fromisoformat(valor).isoformat() == valor:
            return None
    except ValueError:
        pass
    return "tiene que ser una fecha AAAA-MM-DD"


def _error_fecha_hora(valor: Any) -> str | None:
    try:
        if isinstance(valor, str) and datetime.fromisoformat(valor).tzinfo is not None:
            return None
    except ValueError:
        pass
    return "tiene que ser fecha y hora ISO 8601 con zona horaria"


def _error_enlace_drive(valor: Any) -> str | None:
    error = "tiene que ser un enlace https de drive.google.com"
    if not isinstance(valor, str) or len(valor) > LARGO_MAXIMO_TEXTO or re.search(r"\s", valor):
        return error
    try:
        partes = urlsplit(valor)
    except ValueError:
        return error
    es_valido = partes.scheme == "https" and partes.netloc == "drive.google.com" and len(partes.path) > 1
    return None if es_valido else error


def _error_de_tipo(campo: CampoPlantilla, valor: Any) -> str | None:
    match campo.tipo:
        case TipoCampo.TEXTO:
            return _error_texto(valor)
        case TipoCampo.CONTROL:
            return None if isinstance(valor, bool) else "tiene que ser true o false"
        case TipoCampo.ENTERO:
            return _error_entero(valor)
        case TipoCampo.NUMERO:
            return _error_numero(valor)
        case TipoCampo.FECHA:
            return _error_fecha(valor)
        case TipoCampo.FECHA_HORA:
            return _error_fecha_hora(valor)
        case TipoCampo.OPCION:
            return None if valor in campo.opciones else f"tiene que ser una de: {', '.join(campo.opciones)}"
        case TipoCampo.MAC:
            es_mac = isinstance(valor, str) and _PATRON_MAC.fullmatch(valor)
            return None if es_mac else "tiene que ser una MAC AA:BB:CC:DD:EE:FF en mayúsculas"
        case TipoCampo.SHA256:
            es_huella = isinstance(valor, str) and _PATRON_SHA256.fullmatch(valor)
            return None if es_huella else "tiene que ser una huella SHA-256 (64 dígitos hexadecimales en minúscula)"
        case TipoCampo.ENLACE_DRIVE:
            return _error_enlace_drive(valor)


def validar_datos(plantilla: PlantillaRegistro, datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Valida claves y tipos. No exige que esté completo: eso se pide recién al liberar."""
    problemas: list[ProblemaRegistro] = []
    for clave, valor in datos.items():
        campo = plantilla.campo(clave)
        if campo is None:
            problemas.append(ProblemaRegistro(clave, clave, f"no existe en {plantilla.tipo.value} {plantilla.version}"))
            continue
        con_signo = clave in POTENCIAS_CON_SIGNO and datos.get("polaridad_ti") == "negativa_explicada"
        error = _error_numero(valor, con_signo=True) if con_signo else _error_de_tipo(campo, valor)
        if error:
            problemas.append(ProblemaRegistro(clave, campo.etiqueta, error))
    return problemas


def _falta_para_liberar(campo: CampoPlantilla, valor: Any) -> str | None:
    if campo.exigencia is Exigencia.OPCIONAL:
        return None
    if valor is None:
        return "falta completar"
    if campo.exigencia is Exigencia.CUMPLIDO and valor is not True:
        return "control sin cumplir"
    if valor in campo.opciones_que_bloquean:
        return f"con «{valor}» no se puede liberar"
    return None


def conteo_en_tolerancia(conteo_a: int, conteo_b: int) -> bool:
    """|B - A| / A ≤ 1 %, en enteros para no depender del redondeo."""
    return conteo_a > 0 and abs(conteo_b - conteo_a) * 100 <= conteo_a * TOLERANCIA_CONTEO_PCT


def _problemas_conteo(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    problemas: list[ProblemaRegistro] = []
    a, b = datos.get("conteo_a"), datos.get("conteo_b")
    if a is not None and a < MUESTRA_MINIMA_CONTEO:
        problemas.append(
            ProblemaRegistro(
                "conteo_a", "Producción: conteo independiente (A)", f"muestra menor a {MUESTRA_MINIMA_CONTEO} unidades"
            )
        )
    pruebas = (("conteo_b", "Producción", a, b), ("reinicio_b", "Tras reinicio", *_par_reinicio(datos)))
    for clave, prueba, independiente, registrado in pruebas:
        if independiente is None or registrado is None or conteo_en_tolerancia(independiente, registrado):
            continue
        problemas.append(
            ProblemaRegistro(clave, f"{prueba}: diferencia (B-A)/A", f"supera el ±{TOLERANCIA_CONTEO_PCT} %")
        )
    for inicio, fin, prueba in (
        ("conteo_inicio", "conteo_fin", "Producción"),
        ("reinicio_inicio", "reinicio_fin", "Tras reinicio"),
    ):
        if datos.get(inicio) and datos.get(fin):
            if datetime.fromisoformat(datos[fin]) <= datetime.fromisoformat(datos[inicio]):
                problemas.append(ProblemaRegistro(fin, f"{prueba}: fin", "tiene que ser posterior al inicio"))
    return problemas


def _par_reinicio(datos: Mapping[str, Any]) -> tuple[int | None, int | None]:
    return datos.get("reinicio_a"), datos.get("reinicio_b")


def _problemas_umbral(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    detenida, andando, umbral = (datos.get(c) for c in ("p_detenida_w", "p_andando_w", "umbral_marcha_w"))
    if detenida is None or andando is None:
        return []
    if andando <= detenida:
        return [
            ProblemaRegistro(
                "p_andando_w", "Potencia con la línea andando (W)", "tiene que ser mayor que con la línea detenida"
            )
        ]
    esperado = detenida + FRACCION_UMBRAL_MARCHA * (andando - detenida)
    if umbral is not None and abs(umbral - esperado) > REDONDEO_UMBRAL_W:
        return [
            ProblemaRegistro(
                "umbral_marcha_w",
                "Umbral de marcha cargado (W)",
                f"no coincide con P_detenida + 0,3 · (P_andando - P_detenida) = {esperado:.1f} W",
            )
        ]
    return []


def _problemas_medicion(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Si se declara ACEPTABLE, los números lo tienen que respaldar (PR-16, validación de la medición)."""
    if datos.get("validacion_medicion") != "aceptable":
        return []
    problemas: list[ProblemaRegistro] = []
    if datos.get("patron_instrumento") is None:
        problemas.append(ProblemaRegistro("patron_instrumento", "Patrón: instrumento y ficha FR-03", "falta completar"))
    comparaciones = 0
    for magnitud, etiqueta in MAGNITUDES_FR17:
        valores = [datos.get(f"{magnitud}_{columna}") for columna, _ in COLUMNAS_COMPARACION]
        if valores[2] is None:  # Desde FR-17 0.17, la potencia compara contra las exactitudes en cuadratura.
            valores[2] = datos.get(f"{magnitud}_tolerancia")
        presentes = [v for v in valores if v is not None]
        if not presentes:
            continue
        comparaciones += 1
        if len(presentes) < len(valores):
            problemas.append(ProblemaRegistro(magnitud, etiqueta, "comparación incompleta"))
        elif abs(presentes[0] - presentes[1]) > presentes[2]:
            problemas.append(ProblemaRegistro(magnitud, etiqueta, "la diferencia supera la suma de exactitudes"))
    if comparaciones == 0:
        problemas.append(
            ProblemaRegistro("validacion_medicion", "Resultado de la validación", "«aceptable» sin comparaciones")
        )
    return problemas


def _intervalo(datos: Mapping[str, Any], desde: str, hasta: str) -> timedelta | None:
    if datos.get(desde) is None or datos.get(hasta) is None:
        return None
    return datetime.fromisoformat(datos[hasta]) - datetime.fromisoformat(datos[desde])


def _problemas_online(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Dos datos seguidos y el último reciente al verificar (PR-15 y PR-16, paso 9)."""
    problemas: list[ProblemaRegistro] = []
    entre_datos = _intervalo(datos, "online_dato_1_en", "online_dato_2_en")
    if entre_datos is not None and not timedelta(0) < entre_datos <= SEPARACION_MAXIMA_DATOS:
        motivo = "tiene que ser posterior al primero, por no más de 10 minutos"
        problemas.append(ProblemaRegistro("online_dato_2_en", "Hora del segundo dato", motivo))
    antiguedad = _intervalo(datos, "online_dato_2_en", "online_verificado_en")
    if antiguedad is not None and not timedelta(0) <= antiguedad <= SEPARACION_MAXIMA_DATOS:
        motivo = "el último dato tiene que ser de no más de 10 minutos antes"
        problemas.append(ProblemaRegistro("online_verificado_en", "Fecha y hora de la verificación", motivo))
    return problemas


def _problemas_red_y_hora(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Desvío de la hora y respaldo por WiFi de FR-15. Sin respaldo se puede liberar; con un «sí» sin horas, no."""
    problemas: list[ProblemaRegistro] = []
    desvio = datos.get("desvio_hora_s")
    if desvio is not None and desvio > DESVIO_MAXIMO_HORA_S:
        problemas.append(
            ProblemaRegistro("desvio_hora_s", "Desvío de la hora", f"supera los {DESVIO_MAXIMO_HORA_S} segundos")
        )
    if datos.get("wifi_dato_posterior") is True:
        espera = _intervalo(datos, "wifi_desconexion_en", "wifi_dato_en")
        if espera is None or not timedelta(0) < espera <= ESPERA_MAXIMA_WIFI:
            motivo = "faltan las dos horas, o el dato no llegó dentro de los 5 minutos posteriores a la desconexión"
            problemas.append(ProblemaRegistro("wifi_dato_en", "Hora del dato recibido por WiFi", motivo))
    return problemas


def _problemas_polaridad(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Una potencia negativa se admite con su causa por escrito, por ejemplo generación propia (PR-16, paso 7)."""
    if datos.get("polaridad_ti") != "negativa_explicada":
        return []
    exigidos = (
        ("polaridad_causa", "Causa de la potencia negativa"),
        ("polaridad_comprobo", "Quién comprobó la causa"),
    )
    return [
        ProblemaRegistro(clave, etiqueta, "falta completar, porque la polaridad es «negativa explicada»")
        for clave, etiqueta in exigidos
        if not datos.get(clave)
    ]


def _problemas_secuencia(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Con «no», solo se libera si la secuencia es propia de la instalación (PR-16, «Secuencia de fases incorrecta»)."""
    if datos.get("secuencia_fases") != "no":
        return []
    if datos.get("secuencia_comparacion") != "igual":
        motivo = "con la secuencia en «no» solo se libera si la del tablero es igual"
        return [ProblemaRegistro("secuencia_comparacion", "Comparación de la secuencia con el tablero", motivo)]
    exigidos = (
        ("secuencia_tension_ti", "Cada tensión corresponde al TI de su misma fase"),
        ("secuencia_informada", "Secuencia informada al cliente"),
        ("secuencia_informada_a", "A quién se informó la secuencia"),
        ("secuencia_informada_fecha", "Cuándo se informó la secuencia"),
    )
    return [
        ProblemaRegistro(clave, etiqueta, "falta cumplir, porque la secuencia es «no»")
        for clave, etiqueta in exigidos
        if not datos.get(clave)
    ]


def _problemas_reconexiones(datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    cantidad = datos.get("reconexiones_cantidad")
    if cantidad is None or cantidad <= RECONEXIONES_MAXIMAS:
        return []
    return [ProblemaRegistro("reconexiones_cantidad", "Cuántas reconexiones hubo", "tienen que ser menos de 3")]


def _problemas_cos_fi(plantilla: PlantillaRegistro, datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    compara_potencia = (
        datos.get("validacion_medicion") == "aceptable" and datos.get("potencia_activa_patron") is not None
    )
    if plantilla.campo("cos_fi_origen") is None or not compara_potencia or datos.get("cos_fi_origen"):
        return []
    return [ProblemaRegistro("cos_fi_origen", "De dónde sale el cos φ", "falta completar")]


def problemas_para_liberar(plantilla: PlantillaRegistro, datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Lista completa de lo que impide liberar. Vacía si se puede."""
    problemas = [
        ProblemaRegistro(campo.clave, campo.etiqueta, motivo)
        for campo in plantilla.campos
        if (motivo := _falta_para_liberar(campo, datos.get(campo.clave)))
    ]
    # Los campos que una versión no tiene no llegan a `datos`: esas reglas no le agregan exigencias.
    problemas += _problemas_online(datos)
    if plantilla.tipo is TipoRegistroSgc.FR_15:
        return problemas + _problemas_conteo(datos) + _problemas_red_y_hora(datos)
    return [
        *problemas,
        *_problemas_umbral(datos),
        *_problemas_medicion(datos),
        *_problemas_cos_fi(plantilla, datos),
        *_problemas_polaridad(datos),
        *_problemas_secuencia(datos),
        *_problemas_reconexiones(datos),
    ]


def recepcion_pendiente(datos: Mapping[str, Any]) -> bool:
    """Recibido en persona (puesto, nombre y fecha) o por respuesta al correo. Si no, queda pendiente."""
    en_persona = all(datos.get(c) for c in ("recibio_puesto", "recibio_nombre", "recibio_en"))
    return not (en_persona or datos.get("correo_respondido_en"))
