"""tests/unit/test_backfill_historico_no_flapping.py — Prevención de flapping ante backfill histórico (#203)."""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

from src.application.use_cases.ingesta.ingestar_pro15 import IngestarPro15UseCase
from src.application.use_cases.ingesta.resolvedor_dispositivo import (
    ResolvedorDispositivoIngesta,
)
from src.application.use_cases.ingestar_telemetria import IngestarTelemetriaUseCase
from src.application.use_cases.monitorear_salud_dispositivos import (
    MonitorearSaludDispositivosUseCase,
)
from src.domain.telemetria.value_objects import (
    EstadoDispositivo,
    MacAddress,
    ReglaAlertaConectividad,
)
from tests.fakes.telemetria import FakeDispositivosRepo as MockDispositivosRepo
from tests.fakes.telemetria import FakeTelemetriaRepo as MockTelemetriaRepo

MAC_PRO15 = "8C8C29005309"
REGLA_900 = ReglaAlertaConectividad(timeout_segundos=900, segundos_para_alertar=900)


def test_backfill_historico_pro15_no_genera_flapping_offline():
    ResolvedorDispositivoIngesta.limpiar_cache()
    repo_dev = MockDispositivosRepo()
    repo_tel = MockTelemetriaRepo()
    logger = MagicMock()

    telemetria_uc = IngestarTelemetriaUseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        logger=logger,
        granularidad_segundos=0,
    )
    pro15_uc = IngestarPro15UseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        telemetria=telemetria_uc,
        logger=logger,
    )

    t_en_vivo = datetime(2026, 11, 18, 10, 0, 0, tzinfo=timezone.utc)

    # 1. Mensaje en vivo inicial (onoff/status) a las 10:00
    onoff_payload = {
        "device_info": {"sn": "317", "fw": "V3.2.2", "model": "Smart Pro15"},
        "power_on": t_en_vivo.isoformat(),
    }
    pro15_uc.ejecutar(f"pro15/{MAC_PRO15}/onoff/v1", onoff_payload, hora_recepcion=t_en_vivo)

    dev = repo_dev.obtener_por_uid(MacAddress(MAC_PRO15), medidor_id=0)
    assert dev is not None
    assert dev.estado == EstadoDispositivo.ONLINE
    assert dev.visto_por_ultima_vez == t_en_vivo

    # 2. Ráfaga de backfill histórico: paquetes acumulados de hace 3 horas (07:00 a 07:30)
    t_backfill_1 = t_en_vivo - timedelta(hours=3)
    t_backfill_2 = t_en_vivo - timedelta(hours=2, minutes=30)

    backfill_payload = [
        {"id": 0, "t": t_backfill_1.isoformat(), "f": [{"v": 220.0, "i": 10.0, "p": 2200.0, "pf": 0.98}]},
        {"id": 0, "t": t_backfill_2.isoformat(), "f": [{"v": 221.0, "i": 10.5, "p": 2300.0, "pf": 0.98}]},
    ]

    # La ráfaga llega al broker en vivo a las 10:01
    t_recepcion_backfill = t_en_vivo + timedelta(minutes=1)
    pro15_uc.ejecutar(f"pro15/{MAC_PRO15}/inst/v1", backfill_payload, hora_recepcion=t_recepcion_backfill)

    # El dispositivo debe permanecer ONLINE y su visto_por_ultima_vez NO debe haber retrocedido a las 07:00
    dev_post_backfill = repo_dev.obtener_por_uid(MacAddress(MAC_PRO15), medidor_id=0)
    assert dev_post_backfill is not None
    assert dev_post_backfill.estado == EstadoDispositivo.ONLINE
    assert dev_post_backfill.visto_por_ultima_vez >= t_en_vivo

    # 3. El watchdog de vigilancia corre a las 10:05 (5 min después de t_en_vivo, dentro de la ventana de 15 min)
    t_vigilancia = t_en_vivo + timedelta(minutes=5)
    monitor = MonitorearSaludDispositivosUseCase(
        repo_dispositivos=repo_dev,
        repo_telemetria=repo_tel,
        logger=logger,
        regla=REGLA_900,
        generar_alerta=True,
    )
    alertas = monitor.ejecutar(ahora=t_vigilancia)

    # No debe haber alertas ni marcarse offline
    assert alertas == []
    dev_final = repo_dev.obtener_por_uid(MacAddress(MAC_PRO15), medidor_id=0)
    assert dev_final is not None
    assert dev_final.estado == EstadoDispositivo.ONLINE

    # Verificar que el logger nunca registró 'dispositivo_marcado_offline'
    for llamada in logger.info.call_args_list:
        assert llamada.args[0] != "dispositivo_marcado_offline"
