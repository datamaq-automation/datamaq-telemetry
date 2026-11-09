"""tests/integration/test_analitica_optimizacion_csc_api.py — Tests de integración del endpoint GET /api/v1/analitica/optimizacion-csc/{planta_id}."""

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from src.application.dtos.analitica_dto import OptimizacionCSCResponseDTO
from src.domain.telemetria.exceptions import PlantaNoEncontradaError
from src.infrastructure.fastapi.dependencies import (
    get_recomendar_capacidad_convenida_use_case,
    get_usuario_actual,
)
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.server import create_app


def test_endpoint_optimizacion_csc_registrado():
    app = create_app()
    rutas: set[str] = set()
    for ruta in app.routes:
        if hasattr(ruta, "path"):
            rutas.add(ruta.path)
        elif hasattr(ruta, "original_router"):
            for subruta in ruta.original_router.routes:
                if hasattr(subruta, "path"):
                    rutas.add(subruta.path)

    assert "/api/v1/analitica/optimizacion-csc/{planta_id}" in rutas


def test_obtener_optimizacion_csc_exito():
    app = create_app()

    mock_use_case = MagicMock()
    mock_use_case.ejecutar.return_value = OptimizacionCSCResponseDTO(
        planta_id="durax_avellaneda",
        distribuidora="edesur",
        esquema_potencia="capacidad_unica",
        csc_actual_kw=848.4,
        csc_recomendada_kw=930.0,
        ahorro_anual_estimado_ars=450000.0,
        costo_actual_anual_ars=12000000.0,
        costo_optimizado_anual_ars=11550000.0,
        meses_analizados=12,
        cuantil_utilizado=0.3333,
        descargo_legal="Escenario Técnico Sugerido (Informativo).",
    )

    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "user-1", "rol": "superadmin"}
    app.dependency_overrides[resolver_planta_permitida] = lambda: "durax_avellaneda"
    app.dependency_overrides[get_recomendar_capacidad_convenida_use_case] = lambda: mock_use_case

    try:
        client = TestClient(app)
        res = client.get("/api/v1/analitica/optimizacion-csc/durax_avellaneda")
        assert res.status_code == 200
        data = res.json()
        assert data["plantaId"] == "durax_avellaneda"
        assert data["distribuidora"] == "edesur"
        assert data["esquemaPotencia"] == "capacidad_unica"
        assert data["cscActualKw"] == 848.4
        assert data["cscRecomendadaKw"] == 930.0
        assert data["ahorroAnualEstimadoArs"] == 450000.0
        assert data["mesesAnalizados"] == 12
        assert "Escenario Técnico Sugerido" in data["descargoLegal"]
    finally:
        app.dependency_overrides.clear()


def test_obtener_optimizacion_csc_planta_no_encontrada():
    app = create_app()

    mock_use_case = MagicMock()
    mock_use_case.ejecutar.side_effect = PlantaNoEncontradaError("Planta no encontrada.")

    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "user-1", "rol": "superadmin"}
    app.dependency_overrides[resolver_planta_permitida] = lambda: "planta-fantasma"
    app.dependency_overrides[get_recomendar_capacidad_convenida_use_case] = lambda: mock_use_case

    try:
        client = TestClient(app)
        res = client.get("/api/v1/analitica/optimizacion-csc/planta-fantasma")
        assert res.status_code == 404
        assert "no encontrada" in res.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
