"""tests/unit/test_disponibilidad_nilm_router.py — Tests unitarios para POST /api/v1/disponibilidad/nilm/ingestar (datamaq#208)."""

from unittest.mock import MagicMock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.application.use_cases.ingestar_nilm_disponibilidad import IngestarNilmDisponibilidadUseCase
from src.domain.disponibilidad.entities import Maquina
from src.infrastructure.fastapi.dependencies import get_ingestar_nilm_disponibilidad_use_case
from src.infrastructure.fastapi.routes.disponibilidad_router import internal_router
from src.infrastructure.settings.config import Settings, get_settings

_TOKEN = "token-nilm-test-208"


def _payload() -> dict:
    intervalo = {
        "inicio_utc": "2026-11-28T10:00:00Z",
        "fin_utc": "2026-11-28T11:00:00Z",
        "horas": 1.0,
        "energia_kwh_medida": 10.0,
        "potencia_media_kw": 10.0,
        "delta_reactiva_kvar": 2.0,
        "confianza": 0.9,
        "origen": "INFERIDA",
    }
    return {
        "contrato": "nilm.intervalos.v1",
        "generado_en_utc": "2026-11-29T03:05:00Z",
        "fecha_local": "2026-11-28",
        "zona_horaria": "America/Argentina/Buenos_Aires",
        "ventana_utc": {"desde": "2026-11-28T03:00:00Z", "hasta": "2026-11-29T03:00:00Z"},
        "medidor": {"device_id": "dev-1", "etiqueta_ml": "tablero", "ultima_lectura_utc": "2026-11-29T02:59:00Z"},
        "cargas": [{"load_id": "maq-1", "nombre": "Compresor", "intervalos": [intervalo]}],
    }


def _client(token_configurado: str = _TOKEN) -> TestClient:
    app = FastAPI()
    app.include_router(internal_router)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None,
        DEBUG=True,
        DEFAULT_USER_PASSWORD="test-password-123",
        DATAMAQ_INTERNAL_SERVICE_TOKEN=token_configurado,
    )
    repo_m = MagicMock()
    repo_m.obtener_por_dispositivo_id.return_value = Maquina(id="maq-1", dispositivo_id="dev-1", nombre="Compresor")
    repo_m.obtener_por_id.return_value = Maquina(id="maq-1", dispositivo_id="dev-1", nombre="Compresor")
    repo_e = MagicMock()
    repo_e.reemplazar_ventana_nilm.return_value = (0, 1, 0)
    uc = IngestarNilmDisponibilidadUseCase(repo_m, repo_e)
    app.dependency_overrides[get_ingestar_nilm_disponibilidad_use_case] = lambda: uc
    return TestClient(app)


def test_ingestar_nilm_rechaza_sin_token():
    assert _client().post("/api/v1/disponibilidad/nilm/ingestar", json=_payload()).status_code == 401


def test_ingestar_nilm_rechaza_token_invalido():
    resp = _client().post("/api/v1/disponibilidad/nilm/ingestar", json=_payload(), headers={"X-Service-Token": "otro"})
    assert resp.status_code == 401


def test_ingestar_nilm_rechaza_todo_si_el_token_no_esta_configurado():
    for headers in ({}, {"X-Service-Token": ""}, {"X-Service-Token": _TOKEN}):
        resp = _client("").post("/api/v1/disponibilidad/nilm/ingestar", json=_payload(), headers=headers)
        assert resp.status_code == 401


def test_ingestar_nilm_exitoso_con_service_token():
    resp = _client().post("/api/v1/disponibilidad/nilm/ingestar", json=_payload(), headers={"X-Service-Token": _TOKEN})
    assert resp.status_code == 200
    assert resp.json()["eventos_insertados"] == 1
    assert resp.json()["maquinas_actualizadas"] == 1
