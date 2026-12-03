"""src/infrastructure/ocr/verificador_tesseract.py — verifica que Tesseract y su idioma estén disponibles.

Antes de ejecutar el OCR conviene comprobar que el motor se puede usar, para fallar con un mensaje claro y no
con un error críptico a mitad del procesamiento. Se ejecuta `tesseract --list-langs` con la biblioteca estándar
(`subprocess`), con timeout y sin depender de `pytesseract`: sus funciones equivalentes guardan el resultado en
caché durante toda la vida del proceso, no admiten timeout, convierten cualquier `OSError` en "no instalado" y
la de la versión puede terminar el proceso con `SystemExit`.

Tesseract se busca por el PATH del sistema, igual que hace `pytesseract` por defecto; no se configura ninguna
ruta propia. Los mensajes de error son operativos: nunca incluyen rutas, texto reconocido ni datos de facturas.
"""

import math
import re
import subprocess

from src.domain.telemetria.exceptions import OcrNoDisponibleError, OcrTiempoExcedidoError

TESSERACT_EJECUTABLE = "tesseract"  # se resuelve por el PATH del sistema
IDIOMA_POR_DEFECTO = "spa"
# Valor provisorio: `tesseract --list-langs` tarda decenas de milisegundos; el tope solo protege de un cuelgue.
TIMEOUT_VERIFICACION_S = 10

# Un idioma pedido es un código (`spa`) o varios unidos con `+` (`spa+eng`).
_PATRON_IDIOMA_PEDIDO = re.compile(r"[A-Za-z0-9_]+(\+[A-Za-z0-9_]+)*")
# Una línea de la lista de idiomas instalados es un único código (`spa`, `chi_sim`, `script/Latin`).
# El encabezado de la lista tiene espacios, así que nunca coincide.
_PATRON_IDIOMA_INSTALADO = re.compile(r"[A-Za-z0-9_]+(/[A-Za-z0-9_]+)?")


def verificar_tesseract(idioma: str = IDIOMA_POR_DEFECTO, *, timeout_s: float = TIMEOUT_VERIFICACION_S) -> None:
    """Comprueba que Tesseract se pueda ejecutar y que tenga instalado el `idioma` pedido.

    `idioma` es un código de Tesseract (`spa`) o varios unidos con `+` (`spa+eng`); deben estar todos instalados.
    Si todo está bien no devuelve nada. No guarda resultados en caché: cada llamada vuelve a consultar.

    Lanza `OcrNoDisponibleError` (con un mensaje operativo y la causa encadenada cuando existe) si Tesseract no
    está instalado o no está en el PATH, si no se pudo ejecutar (por ejemplo, sin permisos), si terminó con error,
    si no devolvió la lista de idiomas o si falta alguno de los pedidos. Lanza `OcrTiempoExcedidoError` si la
    consulta supera `timeout_s`. Lanza `ValueError` si `idioma` o `timeout_s` son inválidos (error de uso).
    """
    if not _PATRON_IDIOMA_PEDIDO.fullmatch(idioma):
        raise ValueError(f"idioma inválido: {idioma!r}. Debe ser un código de Tesseract o varios unidos con '+'.")
    if not (math.isfinite(timeout_s) and timeout_s > 0):
        raise ValueError(f"timeout_s debe ser un número finito mayor que 0, se recibió {timeout_s}.")

    instalados = _idiomas_instalados(_listar_idiomas(timeout_s))
    if not instalados:
        raise OcrNoDisponibleError("Tesseract no devolvió la lista de idiomas instalados.")

    faltantes = [codigo for codigo in idioma.split("+") if codigo not in instalados]
    if len(faltantes) == 1:
        raise OcrNoDisponibleError(
            f"Falta el idioma '{faltantes[0]}' de Tesseract "
            f"(instalar los datos de idioma; en Ubuntu, el paquete tesseract-ocr-{faltantes[0]})."
        )
    if faltantes:
        nombres = ", ".join(f"'{codigo}'" for codigo in faltantes)
        paquetes = ", ".join(f"tesseract-ocr-{codigo}" for codigo in faltantes)
        raise OcrNoDisponibleError(
            f"Faltan los idiomas {nombres} de Tesseract "
            f"(instalar los datos de idioma; en Ubuntu, los paquetes {paquetes})."
        )


def _listar_idiomas(timeout_s: float) -> str:
    """Ejecuta `tesseract --list-langs` y devuelve su salida (stdout y stderr juntos, ya decodificados)."""
    try:
        resultado = subprocess.run(  # noqa: S603  # ejecutable fijo sin shell
            [TESSERACT_EJECUTABLE, "--list-langs"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=timeout_s,
        )
    except FileNotFoundError as e:
        raise OcrNoDisponibleError("Tesseract no está instalado o no está disponible en el PATH.") from e
    except subprocess.TimeoutExpired as e:
        raise OcrTiempoExcedidoError(f"La verificación de Tesseract superó el tiempo máximo de {timeout_s:g} s.") from e
    except OSError as e:
        raise OcrNoDisponibleError(f"No se pudo ejecutar Tesseract (error del sistema: {type(e).__name__}).") from e

    if resultado.returncode != 0:
        # No se copia su stderr al mensaje: solo el código de salida.
        raise OcrNoDisponibleError(f"Tesseract falló al listar sus idiomas (código de salida {resultado.returncode}).")
    # Según la versión, Tesseract escribe la lista por stdout o por stderr: se juntan.
    return (resultado.stdout + b"\n" + resultado.stderr).decode("utf-8", errors="replace")


def _idiomas_instalados(salida: str) -> set[str]:
    """Extrae los códigos de idioma de la salida de `tesseract --list-langs`.

    Ignora el encabezado y las líneas vacías; `splitlines()` también cubre los finales de línea `\\r\\n` de Windows.
    """
    lineas = (linea.strip() for linea in salida.splitlines())
    return {linea for linea in lineas if _PATRON_IDIOMA_INSTALADO.fullmatch(linea)}
