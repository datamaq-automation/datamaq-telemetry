"""tests/infrastructure/ocr/test_verificador_tesseract.py — Tests de la verificación de Tesseract y su idioma."""

import os
import sys
import time

import pytest

from src.domain.telemetria.exceptions import OcrNoDisponibleError, OcrTiempoExcedidoError
from src.infrastructure.ocr.verificador_tesseract import (
    IDIOMA_POR_DEFECTO,
    TESSERACT_EJECUTABLE,
    TIMEOUT_VERIFICACION_S,
    _idiomas_instalados,
    verificar_tesseract,
)

# Los tests con procesos reales usan un `tesseract` falso (un script de shell) en una carpeta temporal: así se
# ejercita el código real de `subprocess`, sin simularlo y sin necesitar Tesseract instalado.
POSIX = pytest.mark.skipif(
    sys.platform == "win32",
    reason="Usa un ejecutable falso de shell: solo corre en Linux o macOS.",
)

ENCABEZADO = 'List of available languages in "/usr/share/tessdata/" (3):'


def _tesseract_falso(tmp_path, monkeypatch, cuerpo, *, ejecutable=True, con_path_del_sistema=True):
    """Crea un `tesseract` falso en `tmp_path` y deja el PATH apuntando primero a esa carpeta."""
    script = tmp_path / "tesseract"
    script.write_text("#!/bin/sh\n" + cuerpo, encoding="utf-8")
    script.chmod(0o755 if ejecutable else 0o644)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.defpath}" if con_path_del_sistema else str(tmp_path))


def _lista(*idiomas, fin_de_linea="\\n", a_stderr=False):
    """Cuerpo de script que imprime la lista de idiomas como lo hace `tesseract --list-langs`."""
    texto = fin_de_linea.join([ENCABEZADO, *idiomas]) + fin_de_linea
    return f"printf '{texto}'{' >&2' if a_stderr else ''}\n"


def test_los_valores_por_defecto():
    assert TESSERACT_EJECUTABLE == "tesseract"
    assert IDIOMA_POR_DEFECTO == "spa"
    assert TIMEOUT_VERIFICACION_S == 10


# --- Lectura de la lista de idiomas (funciones puras) ---------------------------------------------------------


def test_lee_la_salida_real_de_windows_con_finales_de_linea_crlf():
    salida = 'List of available languages in "C:\\Program Files\\Tesseract-OCR/tessdata/" (3):\r\neng\r\nosd\r\nspa\r\n'

    assert _idiomas_instalados(salida) == {"eng", "osd", "spa"}


def test_lee_codigos_con_guion_bajo_y_con_subcarpeta():
    salida = ENCABEZADO + "\neng\nchi_sim\nscript/Latin\n"

    assert _idiomas_instalados(salida) == {"eng", "chi_sim", "script/Latin"}


@pytest.mark.parametrize(
    "salida",
    ["", "\n\n", ENCABEZADO, ENCABEZADO + "\n", "algo raro con espacios\notra linea rara"],
)
def test_sin_codigos_de_idioma_devuelve_un_conjunto_vacio(salida):
    assert _idiomas_instalados(salida) == set()


def test_ignora_los_espacios_alrededor_de_cada_codigo():
    assert _idiomas_instalados("  spa  \n\teng\t\n") == {"spa", "eng"}


# --- Validación de parámetros --------------------------------------------------------------------------------


@pytest.mark.parametrize("idioma", ["", " ", "spa;ls", "spa+", "+spa", "sp a", "spa++eng", "spa\n"])
def test_idioma_invalido_es_un_error_de_uso(idioma):
    with pytest.raises(ValueError, match="idioma"):
        verificar_tesseract(idioma)


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_timeout_invalido_es_un_error_de_uso(timeout):
    with pytest.raises(ValueError, match="timeout_s"):
        verificar_tesseract("spa", timeout_s=timeout)


# --- Con un Tesseract falso (procesos reales) ----------------------------------------------------------------


@POSIX
def test_sin_tesseract_en_el_path_no_esta_disponible(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))  # carpeta vacía: aunque Tesseract esté instalado, aquí no se encuentra

    with pytest.raises(OcrNoDisponibleError, match="no está instalado o no está disponible en el PATH") as error:
        verificar_tesseract()

    assert isinstance(error.value.__cause__, FileNotFoundError)


@POSIX
def test_con_el_idioma_instalado_no_devuelve_nada(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("eng", "osd", "spa"))

    assert verificar_tesseract() is None
    assert verificar_tesseract("spa") is None


@POSIX
def test_varios_idiomas_instalados_no_devuelve_nada(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("eng", "osd", "spa"))

    assert verificar_tesseract("spa+eng") is None


@POSIX
def test_falta_el_idioma_pedido(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("eng", "osd"))

    with pytest.raises(OcrNoDisponibleError) as error:
        verificar_tesseract("spa")

    assert error.value.mensaje == (
        "Falta el idioma 'spa' de Tesseract (instalar los datos de idioma; en Ubuntu, el paquete tesseract-ocr-spa)."
    )


@POSIX
def test_nombra_solo_el_idioma_que_falta_cuando_se_piden_varios(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("osd", "spa"))

    with pytest.raises(OcrNoDisponibleError, match="Falta el idioma 'eng'"):
        verificar_tesseract("spa+eng")


@POSIX
def test_nombra_todos_los_idiomas_que_faltan(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("osd"))

    with pytest.raises(OcrNoDisponibleError) as error:
        verificar_tesseract("spa+eng")

    assert "Faltan los idiomas 'spa', 'eng'" in error.value.mensaje
    assert "tesseract-ocr-spa, tesseract-ocr-eng" in error.value.mensaje


@POSIX
def test_acepta_la_lista_con_finales_de_linea_crlf(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("eng", "osd", "spa", fin_de_linea="\\r\\n"))

    assert verificar_tesseract("spa") is None


@POSIX
def test_acepta_la_lista_escrita_por_stderr(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("eng", "osd", "spa", a_stderr=True))

    assert verificar_tesseract("spa") is None


@POSIX
def test_un_codigo_de_salida_distinto_de_cero_no_copia_el_stderr(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, 'echo "DETALLE-PRIVADO del fallo" >&2\nexit 3\n')

    with pytest.raises(OcrNoDisponibleError) as error:
        verificar_tesseract()

    assert error.value.mensaje == "Tesseract falló al listar sus idiomas (código de salida 3)."
    assert "DETALLE-PRIVADO" not in error.value.mensaje


@POSIX
@pytest.mark.parametrize("cuerpo", ["exit 0\n", 'echo "algo raro con espacios"\n'])
def test_una_salida_sin_idiomas_no_se_considera_valida(tmp_path, monkeypatch, cuerpo):
    _tesseract_falso(tmp_path, monkeypatch, cuerpo)

    with pytest.raises(OcrNoDisponibleError, match="no devolvió la lista de idiomas instalados"):
        verificar_tesseract()


@POSIX
def test_un_ejecutable_sin_permisos_se_informa_como_error_del_sistema(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, _lista("spa"), ejecutable=False, con_path_del_sistema=False)

    with pytest.raises(OcrNoDisponibleError) as error:
        verificar_tesseract()

    assert error.value.mensaje == "No se pudo ejecutar Tesseract (error del sistema: PermissionError)."
    assert isinstance(error.value.__cause__, PermissionError)


@POSIX
def test_si_tesseract_se_cuelga_lanza_tiempo_excedido_y_lo_corta(tmp_path, monkeypatch):
    _tesseract_falso(tmp_path, monkeypatch, "exec sleep 5\n")

    inicio = time.perf_counter()
    with pytest.raises(OcrTiempoExcedidoError) as error:
        verificar_tesseract(timeout_s=0.3)
    duracion = time.perf_counter() - inicio

    assert error.value.mensaje == "La verificación de Tesseract superó el tiempo máximo de 0.3 s."
    assert duracion < 3  # no esperó los 5 s del proceso: lo cortó al vencer el timeout
    assert error.value.__cause__ is not None


@POSIX
@pytest.mark.parametrize(
    "cuerpo",
    ['echo "x" >&2\nexit 2\n', _lista("eng"), "exit 0\n"],
    ids=["codigo_de_salida", "idioma_faltante", "sin_idiomas"],
)
def test_los_mensajes_no_incluyen_rutas_del_sistema(tmp_path, monkeypatch, cuerpo):
    _tesseract_falso(tmp_path, monkeypatch, cuerpo)

    with pytest.raises(OcrNoDisponibleError) as error:
        verificar_tesseract("spa")

    assert str(tmp_path) not in error.value.mensaje
    assert "/usr/share/tessdata" not in error.value.mensaje
