"""src/domain/sgc/validacion_registros.py — Validación de datos y criterios de liberación de FR-15 y FR-17 (#260)."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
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


def _error_numero(valor: Any) -> str | None:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        return "tiene que ser un número"
    return None if valor >= 0 else "no puede ser negativo"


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
        error = _error_de_tipo(campo, valor)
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


def problemas_para_liberar(plantilla: PlantillaRegistro, datos: Mapping[str, Any]) -> list[ProblemaRegistro]:
    """Lista completa de lo que impide liberar. Vacía si se puede."""
    problemas = [
        ProblemaRegistro(campo.clave, campo.etiqueta, motivo)
        for campo in plantilla.campos
        if (motivo := _falta_para_liberar(campo, datos.get(campo.clave)))
    ]
    if plantilla.tipo is TipoRegistroSgc.FR_15:
        return problemas + _problemas_conteo(datos)
    return problemas + _problemas_umbral(datos) + _problemas_medicion(datos)


def recepcion_pendiente(datos: Mapping[str, Any]) -> bool:
    """Recibido en persona (puesto, nombre y fecha) o por respuesta al correo. Si no, queda pendiente."""
    en_persona = all(datos.get(c) for c in ("recibio_puesto", "recibio_nombre", "recibio_en"))
    return not (en_persona or datos.get("correo_respondido_en"))
