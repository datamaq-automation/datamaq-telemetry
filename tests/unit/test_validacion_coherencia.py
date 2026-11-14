"""tests/unit/test_validacion_coherencia.py — Validación de coherencia fasorial y distorsión armónica (IEEE 1459)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from src.application.use_cases.ingestar_telemetria import _validar_coherencia_fasorial
from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.value_objects import (
    Corriente,
    PotenciaActiva,
    PotenciaAparente,
    PotenciaReactiva,
    Tension,
)


def _crear_fase(p: float, q: float, s: float, thd_i: float | None = None) -> MedicionFase:
    return MedicionFase(
        tension=Tension(voltios=220.0),
        corriente=Corriente(amperios=s / 220.0 if s else 0.0),
        potencia_activa=PotenciaActiva(vatios=p),
        potencia_reactiva=PotenciaReactiva(var=q),
        potencia_aparente=PotenciaAparente(va=s),
        thd_i_porcentaje=thd_i,
    )


def test_coherencia_con_distorsion_armonica_thd_no_dispara_anomalia():
    """Con THD_I=20%, S esperada ≈ 1140.17 VA. S medida = 1180 VA está dentro del 15%."""
    # P=1000, Q=500 -> S_teorica = 1118.03. Con THD=20%, D = 223.6 -> S_esperada = 1140.17
    repo = MagicMock()
    logger = MagicMock()
    ahora = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    lectura = LecturaInstantanea(
        id=None,
        dispositivo_id="dev-01",
        registrado_en=ahora,
        fase_r=_crear_fase(1000.0, 500.0, 1180.0, thd_i=20.0),
        fase_s=_crear_fase(1000.0, 500.0, 1180.0, thd_i=20.0),
        fase_t=_crear_fase(1000.0, 500.0, 1180.0, thd_i=20.0),
    )

    _validar_coherencia_fasorial(lectura, "dev-01", ahora, repo, logger)

    repo.guardar_anomalia.assert_not_called()
    logger.warning.assert_not_called()


def test_coherencia_sin_thd_dentro_tolerancia_ampliada_no_dispara_anomalia():
    """Sin THD, S_medida = 1300 VA (+16.27% sobre fundamental) se tolera por posibles armónicos (<= 25%)."""
    repo = MagicMock()
    logger = MagicMock()
    ahora = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    lectura = LecturaInstantanea(
        id=None,
        dispositivo_id="dev-01",
        registrado_en=ahora,
        fase_r=_crear_fase(1000.0, 500.0, 1300.0, thd_i=None),
        fase_s=_crear_fase(1000.0, 500.0, 1300.0, thd_i=None),
        fase_t=_crear_fase(1000.0, 500.0, 1300.0, thd_i=None),
    )

    _validar_coherencia_fasorial(lectura, "dev-01", ahora, repo, logger)

    repo.guardar_anomalia.assert_not_called()
    logger.warning.assert_not_called()


def test_coherencia_sin_thd_exceso_mayor_a_tolerancia_dispara_anomalia():
    """Sin THD, S_medida = 1500 VA (+34.16% sobre fundamental) excede el 25% y dispara anomalía."""
    repo = MagicMock()
    logger = MagicMock()
    ahora = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    lectura = LecturaInstantanea(
        id=None,
        dispositivo_id="dev-01",
        registrado_en=ahora,
        fase_r=_crear_fase(1000.0, 500.0, 1500.0, thd_i=None),
        fase_s=_crear_fase(1000.0, 500.0, 1150.0, thd_i=None),
        fase_t=_crear_fase(1000.0, 500.0, 1150.0, thd_i=None),
    )

    _validar_coherencia_fasorial(lectura, "dev-01", ahora, repo, logger)

    repo.guardar_anomalia.assert_called_once()
    args, _ = repo.guardar_anomalia.call_args
    assert args[0] == "dev-01"
    assert args[1] > 25.0
    logger.warning.assert_called_once()


def test_coherencia_violacion_fisica_s_menor_que_teorica_dispara_anomalia():
    """S_medida = 800 VA < S_teorica * 0.85 (950.3 VA) es físicamente imposible y dispara anomalía."""
    repo = MagicMock()
    logger = MagicMock()
    ahora = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    lectura = LecturaInstantanea(
        id=None,
        dispositivo_id="dev-01",
        registrado_en=ahora,
        fase_r=_crear_fase(1000.0, 500.0, 800.0),
        fase_s=_crear_fase(1000.0, 500.0, 1120.0),
        fase_t=_crear_fase(1000.0, 500.0, 1120.0),
    )

    _validar_coherencia_fasorial(lectura, "dev-01", ahora, repo, logger)

    repo.guardar_anomalia.assert_called_once()
    args, _ = repo.guardar_anomalia.call_args
    assert args[0] == "dev-01"
    # Déficit: 100 * (1118.03 - 800) / 1118.03 ≈ 28.44%
    assert args[1] > 15.0
    logger.warning.assert_called_once()


def test_coherencia_con_atributos_planos_compatibilidad_fixtures():
    """Soporta objetos con atributos planos potencia_*_{fase} para compatibilidad con fixtures."""

    class MockPlano:
        potencia_activa_r = 1000.0
        potencia_reactiva_r = 500.0
        potencia_aparente_r = 1500.0  # +34%
        potencia_activa_s = 1000.0
        potencia_reactiva_s = 500.0
        potencia_aparente_s = 1120.0
        potencia_activa_t = 1000.0
        potencia_reactiva_t = 500.0
        potencia_aparente_t = 1120.0

    repo = MagicMock()
    logger = MagicMock()
    ahora = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)

    _validar_coherencia_fasorial(MockPlano(), "dev-plano", ahora, repo, logger)

    repo.guardar_anomalia.assert_called_once()
    args, _ = repo.guardar_anomalia.call_args
    assert args[0] == "dev-plano"
    assert args[1] > 25.0
