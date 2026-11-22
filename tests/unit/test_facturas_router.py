# tests/unit/test_facturas_router.py
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.application.dtos.factura_dtos import FacturaParseadaDTO
from src.domain.telemetria.exceptions import FacturaDistribuidoraIlegibleError
from src.infrastructure.fastapi.dependencies import get_usuario_actual
from src.infrastructure.fastapi.routes.facturas_router import (
    MAX_TAMANO_PDF_BYTES,
    get_parsear_factura_pdf_use_case,
    router,
)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    # Autenticación simulada: estos tests cubren la lógica del endpoint, no el login.
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "test", "rol": "operador"}
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_parsear_pdf_exito(client):
    mock_use_case = MagicMock()
    mock_use_case.ejecutar.return_value = FacturaParseadaDTO(
        distribuidora="EDELAP",
        periodo="2024-11",
        total_a_pagar_ars=21031736.78,
    )

    client.app.dependency_overrides[get_parsear_factura_pdf_use_case] = lambda: mock_use_case

    response = client.post(
        "/api/v1/facturas/parsear-pdf",
        files={"file": ("factura.pdf", b"contenido PDF", "application/pdf")},
    )

    assert response.status_code == 200
    assert response.json()["distribuidora"] == "EDELAP"
    assert response.json()["totalAPagarArs"] == 21031736.78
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
