"""tests/unit/test_cal1_manejo_errores.py — Tests unitarios para el manejo de errores y trazabilidad de CAL-1 (#473)."""

from unittest.mock import MagicMock

import pytest

from src.domain.telemetria.ports import LoggerPort
from src.infrastructure.paho_mqtt.mqtt_buffer import BufferMensajesMQTT
from src.infrastructure.settings.logger import StructlogAdapter
from src.infrastructure.yaml import loaders as yaml_loaders


class _LoggerSoloError(LoggerPort):
    def __init__(self) -> None:
        self.llamadas: list[tuple[str, dict[str, object]]] = []

    def info(self, evento: str, **kwargs: object) -> None:
        pass

    def warning(self, evento: str, **kwargs: object) -> None:
        pass

    def error(self, evento: str, **kwargs: object) -> None:
        self.llamadas.append((evento, dict(kwargs)))

    def debug(self, evento: str, **kwargs: object) -> None:
        pass


def test_logger_port_exception_delega_a_error_con_exc_info():
    logger = _LoggerSoloError()
    logger.exception("evento_fallo", recurso="abc")

    assert len(logger.llamadas) == 1
    evento, kwargs = logger.llamadas[0]
    assert evento == "evento_fallo"
    assert kwargs["exc_info"] is True
    assert kwargs["recurso"] == "abc"


def test_structlog_adapter_exception_invoca_logger_subyacente():
    bound = MagicMock()
    adapter = StructlogAdapter(bound)

    adapter.exception("fallo_grave", dispositivo="d1")

    bound.exception.assert_called_once_with("fallo_grave", dispositivo="d1")


def test_mqtt_buffer_registra_warning_si_on_descarte_falla(monkeypatch):
    warnings: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        "src.infrastructure.paho_mqtt.mqtt_buffer.logger.warning",
        lambda ev, **kw: warnings.append((ev, kw)),
    )

    def _descarte_roto(_msg):
        raise RuntimeError("callback roto")

    buf = BufferMensajesMQTT(max_size=1, on_descarte=_descarte_roto)
    buf.encolar("m/wifi/A/inst", {"v": 1})
    buf.encolar("m/wifi/B/inst", {"v": 2})

    assert len(warnings) == 1
    assert warnings[0][0] == "mqtt_buffer_on_descarte_fallo"
    assert warnings[0][1]["topic"] == "m/wifi/A/inst"
    assert "callback roto" in warnings[0][1]["error"]


def test_yaml_loader_registra_warning_en_archivo_corrupto(tmp_path, monkeypatch):
    warnings: list[tuple[str, dict]] = []
    monkeypatch.setattr(
        yaml_loaders.logger,
        "warning",
        lambda ev, **kw: warnings.append((ev, kw)),
    )

    archivo = tmp_path / "roto.yml"
    archivo.write_text("clave: [sin cerrar", encoding="utf-8")

    resultado = yaml_loaders.cargar_yaml_seguro(str(archivo))

    assert resultado is None
    assert len(warnings) == 1
    assert warnings[0][0] == "yaml_carga_fallida"
    assert warnings[0][1]["ruta"] == str(archivo)


def test_consultar_telemetria_propaga_error_bd_al_buscar_por_mac():
    from src.application.use_cases.consultar_telemetria import ConsultarTelemetriaUseCase

    repo_disp = MagicMock()
    repo_disp.obtener_por_id.return_value = None
    repo_disp.obtener_por_uid.side_effect = RuntimeError("BD caída")

    uc = ConsultarTelemetriaUseCase(
        repo_telemetria=MagicMock(),
        repo_dispositivos=repo_disp,
        repo_organizaciones=MagicMock(),
    )

    with pytest.raises(RuntimeError, match="BD caída"):
        uc._buscar_dispositivo("AA:BB:CC:DD:EE:FF")
