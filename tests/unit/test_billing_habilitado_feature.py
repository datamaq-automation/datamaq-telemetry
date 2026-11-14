"""tests/unit/test_billing_habilitado_feature.py.

Equivalencia del comportamiento de producción sin el flag `billing_habilitado` (eliminado en el Issue #117).

Producción siempre corrió con `billing_habilitado=False`: todos actúan como PRO ilimitado y reciben notificaciones.
Estos tests construyen cada componente SIN argumento y verifican ese mismo comportamiento. Escritos primero, contra el
default `True` que había antes de quitar el flag, fallaban; tras quitarlo pasan.
"""

from unittest.mock import Mock

import pytest

from src.application.use_cases.autenticar_usuario import AutenticarUsuarioUseCase
from src.application.use_cases.consultar_telemetria import ConsultarTelemetriaUseCase
from src.domain.auth.services import HashContrasenaService, RateLimiterService
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress
from src.infrastructure.auth.jwt_token_service import JwtTokenService


@pytest.fixture
def hash_service():
    return HashContrasenaService()


@pytest.fixture
def token_service():
    return JwtTokenService("test-secret-key-datamaq-testing")


@pytest.fixture
def rate_limiter():
    return RateLimiterService(max_intentos=5, ventana_segundos=300)


class TestConsultarTelemetriaSinLimites:
    def test_todos_actuan_como_pro_ilimitado(self):
        use_case = ConsultarTelemetriaUseCase(
            repo_telemetria=Mock(),
            repo_dispositivos=Mock(),
        )
        dispositivo = Dispositivo(
            id="dev-001",
            device_uid=MacAddress("00:00:00:00:00:01"),
            nombre="Medidor Test",
            planta_id="planta-001",
        )

        es_pro, _, retencion_dias, min_intervalo = use_case._obtener_contexto_suscripcion(dispositivo)

        assert es_pro is True
        assert retencion_dias is None
        assert min_intervalo == 0


class TestAutenticarUsuarioSinRestricciones:
    def test_me_sin_plan_sin_modo_free_y_con_notificaciones(self, hash_service, token_service, rate_limiter):
        use_case = AutenticarUsuarioUseCase(
            repo_usuarios=Mock(),
            hash_service=hash_service,
            token_service=token_service,
            minutos_validez=120,
            rate_limiter=rate_limiter,
        )

        plan_nombre, modo_free, retention_days, notificaciones = use_case._resolver_estado_plan(
            org_id="org-001", es_cooperativa=False
        )

        assert plan_nombre is None
        assert modo_free is False
        assert retention_days is None
        assert notificaciones is True
