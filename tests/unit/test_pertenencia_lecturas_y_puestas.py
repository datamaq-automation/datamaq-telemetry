"""tests/unit/test_pertenencia_lecturas_y_puestas.py — Los ids del cuerpo pertenecen a quien llama."""

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.infrastructure.fastapi.auth_dependencies import get_acceso_plantas_use_case
from src.infrastructure.fastapi.dependencies import get_dispositivos_repository, get_usuario_actual
from src.infrastructure.fastapi.dependencies_sgc import get_sgc_use_case
from src.infrastructure.fastapi.planta_ownership import resolver_planta_permitida
from src.infrastructure.fastapi.routes.produccion_router import get_registrar_lectura_use_case
from src.infrastructure.fastapi.routes.produccion_router import router as produccion_router
from src.infrastructure.fastapi.routes.sgc_router import router as sgc_router
from src.infrastructure.sqlalchemy.database import get_db_session

LECTURA = {
    "maquinaId": "maq-a",
    "momento": datetime(2026, 12, 11, tzinfo=timezone.utc).isoformat(),
    "variableTipo": "CONTEO_CORTES",
    "deltaValor": 1.0,
    "valorAcumulado": 5.0,
}
PUESTA = {"orden_trabajo_id": "OT-1", "responsable": "tecnico", "fecha_programada": "2026-12-11T00:00:00Z"}


def _app(router, org: str, rol: str = "operador") -> FastAPI:
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_usuario_actual] = lambda: {"sub": "u-1", "rol": rol, "org": org}
    app.dependency_overrides[get_db_session] = lambda: MagicMock()
    app.dependency_overrides[get_acceso_plantas_use_case] = lambda: MagicMock()
    return app


@pytest.mark.parametrize("maquina", [SimpleNamespace(dispositivo_id="dev-a"), None])
def test_lectura_de_maquina_ajena_o_inexistente_responde_404_sin_registrar(maquina):
    use_case = MagicMock()
    app = _app(produccion_router, "org-b")
    app.dependency_overrides[get_registrar_lectura_use_case] = lambda: use_case
    modulo = "src.infrastructure.fastapi.device_ownership"
    with (
        patch(f"{modulo}.get_settings") as settings,
        patch(f"{modulo}.MySQLMaquinasRepository") as repo,
        patch(f"{modulo}._organizacion_de_dispositivo", return_value="org-a"),
    ):
        settings.return_value.AUTH_REQUIRED = True
        repo.return_value.obtener_por_id.return_value = maquina
        r = TestClient(app).post("/api/v1/produccion/lecturas", json=LECTURA)

    assert (r.status_code, r.json()) == (404, {"detail": "maquina_no_encontrada"})
    use_case.ejecutar.assert_not_called()


@pytest.mark.parametrize("dispositivo", [SimpleNamespace(planta_id="planta-a"), None])
def test_puesta_con_dispositivo_de_otra_planta_o_inexistente_responde_404_sin_crear(dispositivo):
    use_case = MagicMock()
    repo = MagicMock()
    repo.obtener_por_id.return_value = dispositivo
    app = _app(sgc_router, "org-b", "superadmin")
    app.dependency_overrides[get_sgc_use_case] = lambda: use_case
    app.dependency_overrides[get_dispositivos_repository] = lambda: repo
    app.dependency_overrides[resolver_planta_permitida] = lambda planta_id: planta_id

    r = TestClient(app).post("/api/v1/sgc/plantas/planta-b/puestas", json={**PUESTA, "dispositivo_id": "dev-a"})

    assert (r.status_code, r.json()) == (404, {"detail": "dispositivo_no_encontrado"})
    use_case.crear.assert_not_called()
