"""tests/unit/test_confirmar_firma_router.py — Ruta `POST /api/v1/cargas/{carga_id}/firma/confirmar`."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from src.application.dtos.carga_dto import CargaResponseDTO
from src.application.use_cases.gestionar_cargas import ResultadoConfirmacionFirma
from src.domain.cargas.exceptions import CargaNoEncontradaError, FirmaNoConfirmableError
from src.domain.cargas.value_objects import CategoriaCarga, NaturalezaElectrica, PatronOperacion
from src.infrastructure.fastapi.dependencies import (
    get_cargas_use_case,
    get_registrar_auditoria_use_case,
    get_usuario_actual,
)
from src.infrastructure.fastapi.device_ownership import verificar_propiedad_dispositivo
from src.infrastructure.fastapi.routes.cargas_router import verificar_acceso_a_carga
from src.infrastructure.fastapi.server import create_app

MEDIDOR_ID = "d48c4900-5301-4000-8000-000000000001"
AHORA = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
RUTA = "/api/v1/cargas/carga-1/firma/confirmar"


def _carga_dto() -> CargaResponseDTO:
    return CargaResponseDTO(
        id="carga-1",
        dispositivo_id=MEDIDOR_ID,
        nombre="Bomba 2",
        categoria=CategoriaCarga.OTROS,
        naturaleza_electrica=NaturalezaElectrica.MOTOR,
        patron_operacion=PatronOperacion.INDETERMINADO,
        potencia_nominal_w=37000.0,
        potencia_esperada_w=37000.0,
        firma=None,
        esta_caracterizada=True,
        activa=True,
        creado_en=AHORA,
        actualizado_en=AHORA,
    )


def _cliente(rol: str = "operador") -> tuple[TestClient, MagicMock, MagicMock]:
    app = create_app()
    cargas = MagicMock()
    auditoria = MagicMock()
    app.dependency_overrides[get_cargas_use_case] = lambda: cargas
    app.dependency_overrides[get_registrar_auditoria_use_case] = lambda: auditoria
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u1", "rol": rol, "usuario": "op@planta"}
    app.dependency_overrides[verificar_propiedad_dispositivo] = lambda: None
    app.dependency_overrides[verificar_acceso_a_carga] = lambda: None
    return TestClient(app), cargas, auditoria


def test_transicion_responde_200_con_la_carga_y_audita() -> None:
    client, cargas, auditoria = _cliente()
    cargas.confirmar_firma.return_value = ResultadoConfirmacionFirma(carga=_carga_dto(), transicion=True)

    respuesta = client.post(RUTA, json={"potencia_nominal_kw": 37.0, "tolerancia_kw": 2.5})

    assert respuesta.status_code == 200
    assert respuesta.json()["id"] == "carga-1"
    auditoria.ejecutar.assert_called_once()
    evento = auditoria.ejecutar.call_args.args[0]
    assert evento.categoria == "METROLOGIA"
    assert evento.accion == "FIRMA_CONFIRMADA"
    assert evento.recurso_tipo == "carga" and evento.recurso_id == "carga-1"
    assert evento.actor_usuario_id == "u1"


def test_ajustes_del_body_llegan_al_caso_de_uso() -> None:
    client, cargas, _ = _cliente()
    cargas.confirmar_firma.return_value = ResultadoConfirmacionFirma(carga=_carga_dto(), transicion=True)

    client.post(RUTA, json={"potencia_nominal_kw": 37.0, "tolerancia_kw": 2.5})

    _, dto = cargas.confirmar_firma.call_args.args
    assert dto.potencia_nominal_kw == 37.0
    assert dto.tolerancia_kw == 2.5


def test_sin_body_confirma_sin_ajustes() -> None:
    client, cargas, _ = _cliente()
    cargas.confirmar_firma.return_value = ResultadoConfirmacionFirma(carga=_carga_dto(), transicion=True)

    respuesta = client.post(RUTA)

    assert respuesta.status_code == 200
    _, dto = cargas.confirmar_firma.call_args.args
    assert dto.potencia_nominal_kw is None and dto.tolerancia_kw is None


def test_idempotente_responde_200_y_no_audita() -> None:
    client, cargas, auditoria = _cliente()
    cargas.confirmar_firma.return_value = ResultadoConfirmacionFirma(carga=_carga_dto(), transicion=False)

    respuesta = client.post(RUTA)

    assert respuesta.status_code == 200
    auditoria.ejecutar.assert_not_called()


def test_firma_no_confirmable_responde_409() -> None:
    client, cargas, auditoria = _cliente()
    cargas.confirmar_firma.side_effect = FirmaNoConfirmableError("La firma de 'carga-1' tiene origen CHAPA.")

    respuesta = client.post(RUTA)

    assert respuesta.status_code == 409
    auditoria.ejecutar.assert_not_called()


def test_carga_inexistente_responde_404() -> None:
    client, cargas, _ = _cliente()
    cargas.confirmar_firma.side_effect = CargaNoEncontradaError("Carga 'carga-1' no encontrada.")

    assert client.post(RUTA).status_code == 404


def test_rol_sin_escritura_responde_403_sin_llegar_al_caso_de_uso() -> None:
    client, cargas, _ = _cliente(rol="visor")

    respuesta = client.post(RUTA)

    assert respuesta.status_code == 403
    cargas.confirmar_firma.assert_not_called()


@pytest.mark.parametrize("rol", ["superadmin", "operador"])
def test_roles_de_escritura_pueden_confirmar(rol: str) -> None:
    client, cargas, _ = _cliente(rol=rol)
    cargas.confirmar_firma.return_value = ResultadoConfirmacionFirma(carga=_carga_dto(), transicion=False)

    assert client.post(RUTA).status_code == 200


def test_potencia_no_positiva_responde_422() -> None:
    client, cargas, _ = _cliente()

    respuesta = client.post(RUTA, json={"potencia_nominal_kw": -1.0})

    assert respuesta.status_code == 422
    cargas.confirmar_firma.assert_not_called()


def test_campo_desconocido_en_el_body_responde_422() -> None:
    client, cargas, _ = _cliente()

    respuesta = client.post(RUTA, json={"umbral": 1.0})

    assert respuesta.status_code == 422
    cargas.confirmar_firma.assert_not_called()


def test_fallo_de_auditoria_no_rompe_la_confirmacion() -> None:
    client, cargas, auditoria = _cliente()
    cargas.confirmar_firma.return_value = ResultadoConfirmacionFirma(carga=_carga_dto(), transicion=True)
    auditoria.ejecutar.side_effect = RuntimeError("base caída")

    assert client.post(RUTA).status_code == 200


def test_la_ruta_exige_control_de_organizacion_por_carga_y_rol_de_escritura() -> None:
    from fastapi.routing import APIRoute

    from src.infrastructure.fastapi.dependencies import requiere_rol_escritura
    from src.infrastructure.fastapi.routes.cargas_router import router

    (ruta,) = [
        r
        for r in router.routes
        if isinstance(r, APIRoute) and r.path.endswith("/{carga_id}/firma/confirmar") and "POST" in (r.methods or set())
    ]
    dependencias = {d.dependency for d in ruta.dependencies}

    assert verificar_acceso_a_carga in dependencias
    assert requiere_rol_escritura in dependencias
