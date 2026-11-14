"""tests/unit/test_resolvedor_dispositivo.py — Tests de auto-registro y logs de auditoría en resolvedor de dispositivos."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from src.application.use_cases.ingesta.resolvedor_dispositivo import ResolvedorDispositivoIngesta
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress


def test_auto_registro_emite_advertencia_dispositivo_sin_planta():
    """Al auto-registrar un dispositivo desconocido, debe emitir advertencia explícita de auditoría."""
    ResolvedorDispositivoIngesta.limpiar_cache()
    repo = MagicMock()
    repo.obtener_por_uid.return_value = None

    def _mock_guardar(disp):
        return disp

    repo.guardar.side_effect = _mock_guardar

    logger = MagicMock()
    ahora = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)
    mac = "AA:BB:CC:DD:EE:01"

    disp = ResolvedorDispositivoIngesta.obtener_o_crear_dispositivo(
        mac_raw=mac,
        dev_info={"device_model": "SmartPlus", "serial_number": "SN-001"},
        ahora=ahora,
        repo_dispositivos=repo,
        permitir_auto_registro=True,
        logger=logger,
        medidor_id=0,
    )

    assert disp is not None
    assert disp.planta_id is None

    # Verificar log estructurado de advertencia requerido por hallazgo A24
    logger.warning.assert_called_once_with(
        "dispositivo_auto_registrado_sin_planta",
        device_uid="AABBCCDDEE01",
        medidor_id=0,
        device_id=disp.id,
    )
    logger.info.assert_called_once_with(
        "nuevo_dispositivo_registrado",
        device_uid="AABBCCDDEE01",
        modelo="SmartPlus",
    )


def test_dispositivo_existente_no_emite_advertencia_auto_registro():
    """Un dispositivo existente no debe emitir la advertencia de auto-registro."""
    ResolvedorDispositivoIngesta.limpiar_cache()
    repo = MagicMock()
    ahora = datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc)
    mac = "AA:BB:CC:DD:EE:02"

    existente = Dispositivo(
        id="dev-existente",
        device_uid=MacAddress(mac),
        nombre="Medidor Existente",
        planta_id="planta-01",
    )
    repo.obtener_por_uid.return_value = existente
    repo.guardar.return_value = existente

    logger = MagicMock()

    disp = ResolvedorDispositivoIngesta.obtener_o_crear_dispositivo(
        mac_raw=mac,
        dev_info=None,
        ahora=ahora,
        repo_dispositivos=repo,
        permitir_auto_registro=True,
        logger=logger,
        medidor_id=0,
    )

    assert disp is not None
    assert disp.id == "dev-existente"
    assert disp.planta_id == "planta-01"

    # No debe haberse emitido la advertencia de auto-registro
    logger.warning.assert_not_called()
