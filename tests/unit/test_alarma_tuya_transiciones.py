"""tests/unit/test_alarma_tuya_transiciones.py — Alarma sonora Tuya en proceso único (#108).

Verifica: las transiciones on/off publican una vez cada una, el publicador se desconecta al apagar y el bucle se
cancela sin dejar tareas ni clientes MQTT abiertos.
"""

import asyncio
from unittest.mock import MagicMock

from src.application.use_cases.monitorear_potencia_y_alarma import MonitorearPotenciaYAlarmaUseCase
from src.domain.notificaciones.ports import PublicadorAlarmaPort
from src.infrastructure.fastapi.alarma_tuya_loop import loop_alarma_sonora_tuya
from src.infrastructure.tuya.tuya_publisher import TuyaPublisher

POTENCIA_CONTRATADA_W = 1000.0


class PublicadorFalso(PublicadorAlarmaPort):
    """Publicador de prueba: registra cada comando y devuelve el resultado indicado."""

    def __init__(self, resultados: list[bool] | None = None) -> None:
        self.comandos: list[bool] = []
        self._resultados = list(resultados or [])

    async def publicar_alarma_sonora(self, activar: bool) -> bool:
        self.comandos.append(activar)
        return self._resultados.pop(0) if self._resultados else True


def _caso_de_uso(publicador: PublicadorFalso, potencias_w: list[float]) -> MonitorearPotenciaYAlarmaUseCase:
    repo = MagicMock()
    repo.obtener_planta_por_id.return_value = object()
    caso = MonitorearPotenciaYAlarmaUseCase(repo, MagicMock(), publicador)
    caso._obtener_potencia_contratada = MagicMock(return_value=POTENCIA_CONTRATADA_W)  # type: ignore[method-assign]
    caso._obtener_potencia_adquirida_viva = MagicMock(side_effect=potencias_w)  # type: ignore[method-assign]
    return caso


def test_transicion_on_y_off_publica_una_vez_cada_una():
    publicador = PublicadorFalso()
    # 95 % (on), 94 % (banda: sin cambio), 80 % (off), 80 % (sin cambio)
    caso = _caso_de_uso(publicador, [950.0, 940.0, 800.0, 800.0])

    for _ in range(4):
        asyncio.run(caso.ejecutar("planta-1"))

    assert publicador.comandos == [True, False]


def test_fallo_de_publicacion_no_cambia_estado_y_reintenta_en_el_siguiente_ciclo():
    publicador = PublicadorFalso(resultados=[False, True])
    caso = _caso_de_uso(publicador, [950.0, 950.0])

    asyncio.run(caso.ejecutar("planta-1"))  # falla: el estado no cambia
    asyncio.run(caso.ejecutar("planta-1"))  # reintenta y tiene éxito

    assert publicador.comandos == [True, True]


def test_desconectar_cierra_conexion_y_detiene_hilo_mqtt():
    cliente = MagicMock()
    cliente.is_connected.return_value = True
    publicador = TuyaPublisher(mqtt_client=cliente)

    publicador.desconectar()

    cliente.disconnect.assert_called_once()
    cliente.loop_stop.assert_called_once()


def test_desconectar_sin_conexion_no_llama_disconnect_pero_detiene_hilo():
    cliente = MagicMock()
    cliente.is_connected.return_value = False
    publicador = TuyaPublisher(mqtt_client=cliente)

    publicador.desconectar()

    cliente.disconnect.assert_not_called()
    cliente.loop_stop.assert_called_once()


class CasoDeUsoFalso:
    """Caso de uso de prueba: registra las plantas evaluadas por el bucle."""

    def __init__(self) -> None:
        self.plantas: list[str] = []

    async def ejecutar(self, planta_id: str) -> None:
        self.plantas.append(planta_id)


def test_bucle_evalua_periodicamente_y_se_cancela_limpio():
    caso = CasoDeUsoFalso()

    async def correr() -> None:
        tarea = asyncio.create_task(loop_alarma_sonora_tuya("planta-1", 0.01, caso))  # type: ignore[arg-type]
        await asyncio.sleep(0.05)
        tarea.cancel()
        await asyncio.gather(tarea, return_exceptions=True)
        assert tarea.done()

    asyncio.run(correr())

    assert len(caso.plantas) >= 1
    assert set(caso.plantas) == {"planta-1"}
