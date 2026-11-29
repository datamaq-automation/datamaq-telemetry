"""tests/infrastructure/ocr/test_limite_ocr_simultaneos.py — tope de OCR simultáneos del fallback de facturas (#197).

Se simula el OCR (`extraer_texto_pdf_escaneado`) con funciones que se quedan esperando un `threading.Event`: así el
momento en que hay N OCR en curso es determinista y los tests no dependen de tiempos ni de Tesseract.
"""

import sys
import threading

import pytest

from src.domain.telemetria.exceptions import OcrNoDisponibleError, OcrTiempoExcedidoError
from src.infrastructure.ocr import texto_pdf_escaneado as modulo
from src.infrastructure.ocr.extractor_texto_ocr import ResultadoOcr

ESPERA_MAXIMA_S = 5
ENSAYOS_DE_CARRERA = 400
HILOS_DE_CARRERA = 8


@pytest.fixture(autouse=True)
def _semaforos_limpios():
    """Los semáforos viven en un registro de proceso (uno por tope): se vacía para que cada test parta de cero."""
    modulo.reiniciar_semaforos_de_ocr()
    yield
    modulo.reiniciar_semaforos_de_ocr()


class OcrControlado:
    """OCR falso: cuenta las llamadas y, si se le pide, se queda dentro hasta que el test lo libere."""

    def __init__(self, texto: str = "texto") -> None:
        self.texto = texto
        self.llamadas = 0
        self.dentro = threading.Semaphore(0)  # se incrementa cada vez que una llamada queda "en curso"
        self.liberar = threading.Event()
        self.bloquear = False
        self.error: Exception | None = None
        self._cerrojo = threading.Lock()

    def __call__(self, contenido_pdf: bytes) -> str:
        with self._cerrojo:
            self.llamadas += 1
        if self.bloquear:
            self.dentro.release()
            assert self.liberar.wait(ESPERA_MAXIMA_S), "el test no liberó el OCR a tiempo"
        if self.error is not None:
            raise self.error
        return self.texto


def _instalar(monkeypatch, ocr: OcrControlado) -> None:
    monkeypatch.setattr(modulo, "extraer_texto_pdf_escaneado", ocr)


def _en_hilo(extraer, resultados: list, contenido: bytes = b"pdf") -> threading.Thread:
    def trabajo() -> None:
        try:
            resultados.append(extraer(contenido))
        except Exception as e:  # el test inspecciona lo que lanzó
            resultados.append(e)

    hilo = threading.Thread(target=trabajo)
    hilo.start()
    return hilo


def _esperar_en_curso(ocr: OcrControlado, cantidad: int) -> None:
    for _ in range(cantidad):
        assert ocr.dentro.acquire(timeout=ESPERA_MAXIMA_S), "el OCR no llegó a quedar en curso"


def test_sin_saturacion_devuelve_el_texto_del_ocr(monkeypatch):
    ocr = OcrControlado(texto="texto reconocido")
    _instalar(monkeypatch, ocr)

    assert modulo.crear_extractor_pdf_escaneado(2)(b"pdf") == "texto reconocido"
    assert ocr.llamadas == 1


def test_modo_detallado_devuelve_resultado_ocr_sin_cambiar_el_modo_predeterminado(monkeypatch):
    resultado = ResultadoOcr(texto="texto reconocido", confianza_media=86.5)
    llamadas: list[bytes] = []
    monkeypatch.setattr(modulo, "reconocer_pdf_escaneado", lambda pdf: llamadas.append(pdf) or resultado)

    assert modulo.crear_extractor_pdf_escaneado(2, detallado=True)(b"pdf") == resultado
    assert llamadas == [b"pdf"]


def test_modo_detallado_rechaza_una_llamada_si_el_semaforo_compartido_esta_lleno(monkeypatch):
    resultado = ResultadoOcr(texto="texto reconocido", confianza_media=86.5)
    dentro = threading.Event()
    liberar = threading.Event()
    llamadas: list[bytes] = []

    def reconocer(contenido_pdf: bytes) -> ResultadoOcr:
        llamadas.append(contenido_pdf)
        dentro.set()
        assert liberar.wait(ESPERA_MAXIMA_S), "el test no liberó el OCR detallado a tiempo"
        return resultado

    monkeypatch.setattr(modulo, "reconocer_pdf_escaneado", reconocer)
    extraer_detallado = modulo.crear_extractor_pdf_escaneado(1, detallado=True)
    resultados: list = []
    hilo = _en_hilo(extraer_detallado, resultados, b"primer-pdf")

    try:
        assert dentro.wait(ESPERA_MAXIMA_S), "el primer OCR detallado no llegó a iniciarse"
        with pytest.raises(OcrNoDisponibleError, match="OCR está ocupado"):
            extraer_detallado(b"segundo-pdf")
        assert llamadas == [b"primer-pdf"]
    finally:
        liberar.set()
        hilo.join(timeout=ESPERA_MAXIMA_S)

    assert not hilo.is_alive(), "el primer OCR detallado no terminó"
    assert resultados == [resultado]


def test_el_cupo_detallado_se_libera_tras_un_ocr_que_falla(monkeypatch):
    error = RuntimeError("fallo detallado")
    resultado = ResultadoOcr(texto="texto reconocido", confianza_media=86.5)
    llamadas = 0

    def reconocer(contenido_pdf: bytes) -> ResultadoOcr:
        nonlocal llamadas
        llamadas += 1
        if llamadas == 1:
            raise error
        return resultado

    monkeypatch.setattr(modulo, "reconocer_pdf_escaneado", reconocer)
    extraer = modulo.crear_extractor_pdf_escaneado(1, detallado=True)

    with pytest.raises(RuntimeError, match="fallo detallado"):
        extraer(b"pdf")

    assert extraer(b"pdf") == resultado
    assert llamadas == 2


@pytest.mark.parametrize("tope", [0, -1])
def test_un_tope_menor_que_1_es_un_error_de_uso(tope):
    with pytest.raises(ValueError, match="max_concurrentes"):
        modulo.crear_extractor_pdf_escaneado(tope)


def test_el_cupo_se_libera_tras_un_ocr_exitoso(monkeypatch):
    ocr = OcrControlado()
    _instalar(monkeypatch, ocr)
    extraer = modulo.crear_extractor_pdf_escaneado(1)

    for _ in range(3):  # con tope 1, si el cupo no se liberara la segunda llamada fallaría
        assert extraer(b"pdf") == "texto"

    assert ocr.llamadas == 3


@pytest.mark.parametrize("error", [OcrTiempoExcedidoError("tiempo"), RuntimeError("fallo inesperado")])
def test_el_cupo_se_libera_tras_un_ocr_que_falla(monkeypatch, error):
    ocr = OcrControlado()
    ocr.error = error
    _instalar(monkeypatch, ocr)
    extraer = modulo.crear_extractor_pdf_escaneado(1)

    with pytest.raises(type(error)):
        extraer(b"pdf")

    ocr.error = None
    assert extraer(b"pdf") == "texto"  # el cupo volvió a estar libre


def test_con_el_tope_alcanzado_rechaza_al_instante_sin_invocar_el_ocr(monkeypatch):
    ocr = OcrControlado()
    ocr.bloquear = True
    _instalar(monkeypatch, ocr)
    extraer = modulo.crear_extractor_pdf_escaneado(1)
    resultados: list = []
    hilo = _en_hilo(extraer, resultados)
    _esperar_en_curso(ocr, 1)

    try:
        with pytest.raises(OcrNoDisponibleError, match="ocupado"):
            extraer(b"otro pdf")
        assert ocr.llamadas == 1  # la rechazada no llegó al OCR
    finally:
        ocr.liberar.set()
        hilo.join(ESPERA_MAXIMA_S)

    assert resultados == ["texto"]


def test_un_tope_de_2_deja_pasar_dos_y_rechaza_la_tercera(monkeypatch):
    ocr = OcrControlado()
    ocr.bloquear = True
    _instalar(monkeypatch, ocr)
    extraer = modulo.crear_extractor_pdf_escaneado(2)
    resultados: list = []
    hilos = [_en_hilo(extraer, resultados) for _ in range(2)]
    _esperar_en_curso(ocr, 2)

    try:
        with pytest.raises(OcrNoDisponibleError):
            extraer(b"tercero")
        assert ocr.llamadas == 2
    finally:
        ocr.liberar.set()
        for hilo in hilos:
            hilo.join(ESPERA_MAXIMA_S)

    assert resultados == ["texto", "texto"]


def test_el_cupo_vuelve_a_estar_libre_cuando_termina_el_ocr_en_curso(monkeypatch):
    ocr = OcrControlado()
    ocr.bloquear = True
    _instalar(monkeypatch, ocr)
    extraer = modulo.crear_extractor_pdf_escaneado(1)
    resultados: list = []
    hilo = _en_hilo(extraer, resultados)
    _esperar_en_curso(ocr, 1)
    ocr.liberar.set()
    hilo.join(ESPERA_MAXIMA_S)

    ocr.bloquear = False
    assert extraer(b"pdf") == "texto"


def test_dos_extractores_con_el_mismo_tope_comparten_el_cupo(monkeypatch):
    # El router arma un extractor nuevo por solicitud: el tope debe ser del proceso, no de cada extractor.
    ocr = OcrControlado()
    ocr.bloquear = True
    _instalar(monkeypatch, ocr)
    primero = modulo.crear_extractor_pdf_escaneado(1)
    segundo = modulo.crear_extractor_pdf_escaneado(1)
    resultados: list = []
    hilo = _en_hilo(primero, resultados)
    _esperar_en_curso(ocr, 1)

    try:
        with pytest.raises(OcrNoDisponibleError):
            segundo(b"pdf")
    finally:
        ocr.liberar.set()
        hilo.join(ESPERA_MAXIMA_S)


def test_el_semaforo_se_crea_una_sola_vez_aunque_lo_pidan_varios_hilos_a_la_vez():
    # Regresión: con `functools.cache`, dos solicitudes simultáneas en el primer uso podían crear semáforos distintos
    # (con 8 hilos y cambios de hilo muy frecuentes ocurría en alrededor del 6 % de los ensayos) y superar el tope.
    # Cientos de ensayos con los hilos soltados a la vez por una barrera hacen que, sin el candado, el test falle.
    intervalo_original = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        for _ in range(ENSAYOS_DE_CARRERA):
            modulo.reiniciar_semaforos_de_ocr()
            barrera = threading.Barrier(HILOS_DE_CARRERA)
            semaforos: list = []

            def pedir(barrera=barrera, semaforos=semaforos) -> None:
                barrera.wait(ESPERA_MAXIMA_S)
                semaforos.append(modulo._semaforo_de_ocr(2))

            hilos = [threading.Thread(target=pedir) for _ in range(HILOS_DE_CARRERA)]
            for hilo in hilos:
                hilo.start()
            for hilo in hilos:
                hilo.join(ESPERA_MAXIMA_S)

            assert len(semaforos) == HILOS_DE_CARRERA
            assert len({id(semaforo) for semaforo in semaforos}) == 1
    finally:
        sys.setswitchinterval(intervalo_original)


def test_cada_tope_tiene_su_propio_semaforo_y_se_reutiliza():
    assert modulo._semaforo_de_ocr(1) is modulo._semaforo_de_ocr(1)
    assert modulo._semaforo_de_ocr(1) is not modulo._semaforo_de_ocr(2)
