"""src/infrastructure/pdfplumber/formatos_factura.py — conversión segura y validación de formato de los campos de la factura.

El texto de la factura, venga de `pdfplumber` o del OCR, se convierte en números, período, días y número de factura
con estas funciones. Un valor mal formado no se "adivina": lanza `FacturaDistribuidoraIlegibleError`, el error de
dominio que el router ya traduce a 422, y nunca un `ValueError` sin traducir. Los mensajes describen el problema pero no
repiten el valor leído, que puede venir del OCR y tener datos privados.

Solo valida formatos y los rangos que el proyecto respalda (el mes del período y al menos un día facturado). No hay
cotas arbitrarias de potencias, importes ni días: no hay evidencia en el código o los tests para fijarlas.
"""

import math
import re

from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError

# Formatos numéricos aceptados (se comparan con `fullmatch`, solo con dígitos ASCII). Una entrada que no los cumple no
# se "adivina": se rechaza con `FacturaDistribuidoraIlegibleError`, el error que ya usa el parser para lo que no entiende.
_RE_IMPORTE_AR = re.compile(r"(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+)(?:,[0-9]+)?")  # 1.234,56 · 1.356.376 · 1234,56
_RE_NUMERO_COMA = re.compile(r"[0-9]+(?:,[0-9]+)?")  # 329,580 (sin separador de miles)
_RE_NUMERO_KW = re.compile(r"[0-9]+(?:\.[0-9]+)?")  # 800.000 (el punto es decimal, no de miles)
_RE_ENTERO = re.compile(r"[0-9]+")
_RE_MES = re.compile(r"0[1-9]|1[0-2]")  # dos dígitos, de 01 a 12
_RE_NUMERO_FACTURA = re.compile(r"[0-9]+(?:-[0-9]+)*")  # 0020-00012411 · 123456-1: grupos de dígitos unidos por guiones


def _no_se_entiende(que: str, ejemplo: str) -> FacturaDistribuidoraIlegibleError:
    """Error para un valor mal formado. No incluye el valor leído: puede venir del OCR y tener datos privados."""
    return FacturaDistribuidoraIlegibleError(
        f"{que} con formato inválido en la factura (se esperaba, por ejemplo, {ejemplo})."
    )


def _como_float(texto_normalizado: str, que: str, ejemplo: str) -> float:
    """`float()` de un texto que ya cumplió su formato. Rechaza lo que no cabe en un float (inf), que `float()` acepta."""
    valor = float(texto_normalizado)
    if not math.isfinite(valor):
        raise _no_se_entiende(que, ejemplo)
    return valor


def _numero_ar(texto: str, campo: str = "Importe") -> float:
    """Convierte un importe en $ con formato AR ('20.877.663,46', '.' miles ',' decimal) a float.

    También sirve para números sin decimales pero con separador de miles ('1.356.376'). Los miles deben ir agrupados
    de a tres ('1.23.456,78' y '12.34' se rechazan, porque quitar los puntos a ciegas daría otro valor)."""
    limpio = texto.strip()
    if _RE_IMPORTE_AR.fullmatch(limpio) is None:
        raise _no_se_entiende(campo, "1.234,56")
    return _como_float(limpio.replace(".", "").replace(",", "."), campo, "1.234,56")


def _numero_coma(texto: str, campo: str = "Cantidad") -> float:
    """Convierte un número con coma decimal simple, sin separador de miles ('329,580' -> 329.58)."""
    limpio = texto.strip()
    if _RE_NUMERO_COMA.fullmatch(limpio) is None:
        raise _no_se_entiende(campo, "329,580")
    return _como_float(limpio.replace(",", "."), campo, "329,580")


def _numero_kw(texto: str, campo: str = "Magnitud") -> float:
    """Convierte una magnitud de kWh/kW: la factura de EdeLAP las trae con '.' decimal simple
    ('800.000' = 800.0 kW), no con el formato AR de miles que sí usan los importes en $."""
    limpio = texto.strip()
    if _RE_NUMERO_KW.fullmatch(limpio) is None:
        raise _no_se_entiende(campo, "800.000")
    return _como_float(limpio, campo, "800.000")


def _numero_entero(texto: str, campo: str = "Valor") -> float:
    """Convierte un entero sin signo ni separadores (demanda registrada, lecturas de energía) a float."""
    limpio = texto.strip()
    if _RE_ENTERO.fullmatch(limpio) is None:
        raise _no_se_entiende(campo, "750")
    return _como_float(limpio, campo, "750")


def _periodo(anio: str, mes: str) -> str:
    """Arma el período 'AAAA-MM'. El mes debe ir de 01 a 12; el año no se acota (no hay una regla del proyecto)."""
    if _RE_MES.fullmatch(mes) is None:
        raise FacturaDistribuidoraIlegibleError(
            "El período de la factura tiene un mes inválido (se esperaba de 01 a 12)."
        )
    return f"{anio}-{mes}"


def _dias_facturados(texto: str) -> int:
    """Días facturados: un entero de al menos 1 (un período sin días no existe). No hay un máximo respaldado."""
    limpio = texto.strip()
    if _RE_ENTERO.fullmatch(limpio) is None:
        raise _no_se_entiende("Días facturados", "30")
    try:
        dias = int(limpio)
    except ValueError as e:  # un entero con miles de dígitos supera el límite de conversión de Python
        raise _no_se_entiende("Días facturados", "30") from e
    if dias < 1:
        raise FacturaDistribuidoraIlegibleError("Los días facturados deben ser al menos 1.")
    return dias


def _numero_factura(texto: str) -> str:
    """Número de factura: grupos de dígitos unidos por guiones ('0020-00012411', '123456-1'). Sin dígitos no vale."""
    limpio = texto.strip()
    if _RE_NUMERO_FACTURA.fullmatch(limpio) is None:
        raise _no_se_entiende("Número de factura", "0020-00012411")
    return limpio
