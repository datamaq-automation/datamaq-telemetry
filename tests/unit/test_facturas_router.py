# tests/unit/test_facturas_router.py
import logging
import threading
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.application.use_cases.parsear_factura_pdf import ParsearFacturaPdfUseCase
from src.domain.telemetria.exceptions import (
    FacturaDistribuidoraIlegibleError,
    OcrNoDisponibleError,
    OcrTiempoExcedidoError,
)
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.routes.facturas_router import (
    MAX_TAMANO_PDF_BYTES,
    get_parsear_factura_pdf_use_case,
    router,
)
from src.infrastructure.pdfplumber import extractor_factura_en_memoria as extractor_en_memoria


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    # Autenticación simulada: estos tests cubren la lógica del endpoint, no el login.
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "test", "rol": "operador"}
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize("metodo", ["texto_nativo", "ocr"])
def test_parsear_pdf_exito(client, metodo):
    mock_use_case = MagicMock()
    mock_use_case.ejecutar.return_value = FacturaParseadaDTO(
        distribuidora="EDELAP",
        periodo="2024-11",
        total_a_pagar_ars=20877663.46,
        metodo_extraccion=metodo,
    )

    client.app.dependency_overrides[get_parsear_factura_pdf_use_case] = lambda: mock_use_case

    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", b"contenido PDF", "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["distribuidora"] == "EDELAP"
    assert response.json()["totalAPagarArs"] == 20877663.46
    assert response.json()["metodoExtraccion"] == metodo
    mock_use_case.ejecutar.assert_called_once_with(b"contenido PDF")


def test_parsear_pdf_rechaza_tipo_incorrecto(client):
    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.txt", b"texto", "text/plain")},
    )

    assert response.status_code == 415


def test_parsear_pdf_rechaza_archivo_vacio(client):
    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", b"", "application/pdf")},
    )

    assert response.status_code == 400


def test_parsear_pdf_rechaza_archivo_demasiado_grande(client):
    contenido = b"x" * (MAX_TAMANO_PDF_BYTES + 1)

    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", contenido, "application/pdf")},
    )

    assert response.status_code == 413


def test_parsear_pdf_error_de_extraccion(client):
    mock_use_case = MagicMock()
    mock_use_case.ejecutar.side_effect = FacturaDistribuidoraIlegibleError("No se pudo leer la factura.")

    client.app.dependency_overrides[get_parsear_factura_pdf_use_case] = lambda: mock_use_case

    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", b"contenido PDF", "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "No se pudo leer la factura."


def _post_con_error(client, error: Exception):
    mock_use_case = MagicMock()
    mock_use_case.ejecutar.side_effect = error

    client.app.dependency_overrides[get_parsear_factura_pdf_use_case] = lambda: mock_use_case

    return client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", b"contenido PDF", "application/pdf")},
    )


def test_parsear_pdf_ocr_no_disponible_responde_503(client):
    response = _post_con_error(client, OcrNoDisponibleError("detalle interno de Tesseract"))

    assert response.status_code == 503
    assert response.json()["detail"] == "ocr_no_disponible"


def test_parsear_pdf_ocr_tiempo_excedido_responde_504(client):
    response = _post_con_error(client, OcrTiempoExcedidoError("detalle interno del tiempo"))

    assert response.status_code == 504
    assert response.json()["detail"] == "ocr_tiempo_excedido"


@pytest.mark.parametrize(
    "error",
    [
        OcrNoDisponibleError("secreto-interno: /usr/bin/tesseract no encontrado"),
        OcrTiempoExcedidoError("secreto-interno: página 3, límite 30 s"),
    ],
)
def test_parsear_pdf_los_errores_ocr_no_filtran_mensajes_internos(client, error):
    response = _post_con_error(client, error)

    assert "secreto-interno" not in response.text


def test_parsear_pdf_ejecuta_el_caso_de_uso_fuera_del_hilo_del_event_loop(client):
    hilos: dict[str, int] = {}
    mock_use_case = MagicMock()

    def ejecutar(contenido: bytes) -> FacturaParseadaDTO:
        hilos["caso_de_uso"] = threading.get_ident()
        return FacturaParseadaDTO(distribuidora="EDELAP", total_a_pagar_ars=1.0)

    mock_use_case.ejecutar.side_effect = ejecutar

    async def obtener_caso_de_uso() -> MagicMock:
        # Las dependencias `async` se resuelven en el event loop: este es el hilo del loop.
        hilos["event_loop"] = threading.get_ident()
        return mock_use_case

    client.app.dependency_overrides[get_parsear_factura_pdf_use_case] = obtener_caso_de_uso

    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", b"contenido PDF", "application/pdf")},
    )

    assert response.status_code == 200
    assert hilos["caso_de_uso"] != hilos["event_loop"]


def test_generar_informe_exitoso(client):
    response = client.post(
        "/api/v1/facturas/generar-informe",
        json={
            "distribuidora": "EDELAP",
            "cosPhi": 0.90,
            "potenciaMaximaRegistradaKw": 500,
            "totalAPagarArs": 100000,
        },
    )

    assert response.status_code == 200

    datos = response.json()
    assert datos["cosPhiActual"] == 0.90
    assert datos["cosPhiObjetivo"] == 0.98
    assert datos["potenciaReactivaCompensacionKvar"] > 0
    assert len(datos["recomendaciones"]) > 0
    assert "resumenEjecutivo" in datos


# --- Valores malformados del extractor real (Step 6.1) ---------------------------------------------------------------

# DATOS SINTÉTICOS: no es una factura real. Las filas de potencia son coherentes entre sí (demanda = lectura x constante):
# la fila punta repite la fila del fixture 2024-11 (565 x 1,800 = 1017,0, que se imprime 1017) y las de resto y valle usan
# la constante 1,000 para que sus demandas de prueba (800 y 750) sigan cerrando con la lectura.
TEXTO_EDELAP_CON_TRANSPORTE = """EMPRESA DISTRIBUIDORA LA PLATA
    Período:
    202411 Nº de factura
    Transporte Punta: {punta} Transporte Fuera Punta: 450.000
    Potencia punta 596 565 1.800 1017 R
    Potencia resto 605 800 1.000 800 R
    Potencia valle 605 750 1.000 750 R
    Nº de factura: 123456-1
    Días: 30
    Vencimientos Recargo
    1º 10/12/2024 20.877.663,46
    """


def _post_con_extractor_real(client, monkeypatch, texto: str):
    monkeypatch.setattr(extractor_en_memoria, "_extraer_texto_desde_bytes", lambda contenido: texto)
    use_case = ParsearFacturaPdfUseCase(extractor_en_memoria.ExtractorFacturaEnMemoria())
    client.app.dependency_overrides[get_parsear_factura_pdf_use_case] = lambda: use_case
    return client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", b"contenido PDF", "application/pdf")},
    )


@pytest.mark.parametrize("punta", ["1.2.3", ".", "500."])
def test_parsear_pdf_con_una_potencia_malformada_responde_422_y_no_un_error_del_servidor(client, monkeypatch, punta):
    """Antes un `1.2.3` llegaba como `ValueError` sin traducir (error 500); ahora es el error de dominio de siempre."""
    respuesta = _post_con_extractor_real(client, monkeypatch, TEXTO_EDELAP_CON_TRANSPORTE.format(punta=punta))

    assert respuesta.status_code == 422
    assert "Potencia contratada punta" in respuesta.json()["detail"]


def test_parsear_pdf_con_un_valor_malformado_no_devuelve_el_valor_leido(client, monkeypatch):
    respuesta = _post_con_extractor_real(client, monkeypatch, TEXTO_EDELAP_CON_TRANSPORTE.format(punta="7.7.7"))

    assert respuesta.status_code == 422
    assert "7.7.7" not in respuesta.json()["detail"]


def test_parsear_pdf_con_un_formato_valido_sigue_respondiendo_200(client, monkeypatch):
    respuesta = _post_con_extractor_real(client, monkeypatch, TEXTO_EDELAP_CON_TRANSPORTE.format(punta="500.000"))

    assert respuesta.status_code == 200
    cuerpo = respuesta.json()
    assert cuerpo["periodo"] == "2024-11"
    assert cuerpo["potenciaContratadaPuntaKw"] == 500.0
    assert cuerpo["totalAPagarArs"] == 20877663.46


def test_parsear_pdf_con_una_incoherencia_responde_200_con_el_valor_leido_y_solo_la_registra(
    client, monkeypatch, caplog
):
    """Step 6.2: una demanda que no cierra con su lectura x constante se registra, pero no bloquea ni se corrige."""
    texto = TEXTO_EDELAP_CON_TRANSPORTE.format(punta="500.000").replace("1.800 1017 R", "1.800 1027 R")

    with caplog.at_level(logging.WARNING, logger="src.infrastructure.pdfplumber.coherencia_factura"):
        respuesta = _post_con_extractor_real(client, monkeypatch, texto)

    assert respuesta.status_code == 200
    assert respuesta.json()["potenciaRegistradaPuntaKw"] == 1027.0
    mensajes = [r.getMessage() for r in caplog.records]
    assert "Incoherencia en la factura: regla=R4 campo=potencia_registrada_punta filas=1" in mensajes
    assert all("1027" not in m for m in mensajes)
