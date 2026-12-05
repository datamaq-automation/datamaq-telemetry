"""tests/unit/test_ingestar_automate_flancos.py — Ingesta del Automate por flancos y tiempo del equipo (issue #289, punto 3).

Payloads sintéticos del formato documentado (`docs/powermeter_mqtt_protocol.md`, §6). Sin hardware.
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from src.application.use_cases.ingesta.ingestar_automate import IngestarAutomateUseCase
from src.domain.automate.entities import EstadoEntradaAutomate
from src.domain.automate.ports import RepositorioEstadosEntradaAutomatePort
from src.domain.automate.value_objects import FuenteEstadoAutomate
from src.domain.cargas.entities import Carga
from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.value_objects import MacAddress

MAC = "AABBCCDDEEFF"
TOPICO_INST = f"auto24v4m/{MAC}/inst/io/v1"
TOPICO_RT = f"auto24v4m/{MAC}/rt/io/v1"
TOPICO_DATALOGGER = f"auto24v4m/{MAC}/datalogger/v1"
TOPICO_ONOFF = f"auto24v4m/{MAC}/onoff/v1"
DESVIO_SIN_LIMITE = 1e9  # para tests que no miran el desvío


class CargasEnMemoria(RepositorioCargasPort):
    def __init__(self, *cargas: Carga) -> None:
        self._cargas = list(cargas)

    def obtener_por_id(self, carga_id: str) -> Carga | None:
        return next((c for c in self._cargas if c.id == carga_id), None)

    def obtener_por_nombre(self, dispositivo_id: str, nombre: str) -> Carga | None:
        return None

    def listar_por_dispositivo(self, dispositivo_id: str, solo_activas: bool = False) -> list[Carga]:
        return []

    def listar(self) -> list[Carga]:
        return list(self._cargas)

    def guardar(self, carga: Carga) -> Carga:
        return carga


class EstadosEnMemoria(RepositorioEstadosEntradaAutomatePort):
    def __init__(self) -> None:
        self.filas: list[EstadoEntradaAutomate] = []

    def guardar(self, estado: EstadoEntradaAutomate) -> bool:
        if any(
            f.dispositivo_id == estado.dispositivo_id and f.canal == estado.canal and f.t_utc == estado.t_utc
            for f in self.filas
        ):
            return False
        self.filas.append(estado)
        return True

    def ultimo_estado(self, dispositivo_id: str, canal: int) -> EstadoEntradaAutomate | None:
        candidatos = [f for f in self.filas if f.dispositivo_id == dispositivo_id and f.canal == canal]
        return max(candidatos, key=lambda f: f.t_utc) if candidatos else None

    def estado_previo(self, dispositivo_id: str, canal: int, antes_de: datetime) -> EstadoEntradaAutomate | None:
        candidatos = [
            f for f in self.filas if f.dispositivo_id == dispositivo_id and f.canal == canal and f.t_utc < antes_de
        ]
        return max(candidatos, key=lambda f: f.t_utc) if candidatos else None

    def listar_por_ventana(
        self, dispositivo_id: str, canal: int, desde: datetime, hasta: datetime
    ) -> list[EstadoEntradaAutomate]:
        candidatos = [
            f
            for f in self.filas
            if f.dispositivo_id == dispositivo_id and f.canal == canal and desde <= f.t_utc <= hasta
        ]
        return sorted(candidatos, key=lambda f: f.t_utc)


@pytest.fixture(autouse=True)
def _estado_limpio() -> None:
    IngestarAutomateUseCase.limpiar_estado()


@pytest.fixture()
def dispositivo() -> Dispositivo:
    return Dispositivo(id="auto-uuid-1", device_uid=MacAddress(MAC), nombre="Automate-EEFF", modelo="Automate24V4M")


@pytest.fixture()
def repo_disp(dispositivo: Dispositivo) -> MagicMock:
    repo = MagicMock()
    repo.obtener_por_uid.return_value = dispositivo
    repo.guardar.side_effect = lambda d: d
    return repo


def _contactor(canal: int = 3) -> Carga:
    return Carga(
        id=f"motor-{canal}",
        dispositivo_id="medidor",
        nombre=f"Motor {canal}",
        automate_device_id="auto-uuid-1",
        canal_entrada=canal,
    )


def _t(segundos_atras: float = 0.5, base: datetime | None = None) -> str:
    instante = (base or datetime.now(timezone.utc)) - timedelta(seconds=segundos_atras)
    return instante.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _caso(repo_disp: MagicMock, **kwargs) -> IngestarAutomateUseCase:
    kwargs.setdefault("desvio_maximo_s", DESVIO_SIN_LIMITE)
    return IngestarAutomateUseCase(repo_dispositivos=repo_disp, permitir_auto_registro=True, **kwargs)


# --- Flancos, no niveles ----------------------------------------------------------------------------


def test_mensaje_periodico_con_nivel_alto_sostenido_no_suma_impulsos(repo_disp: MagicMock) -> None:
    calculador = MagicMock()
    calculador.determinar_estado.return_value = "PARADA"
    disponibilidad = MagicMock()
    caso = _caso(repo_disp, calculador_cadencia=calculador, disponibilidad_use_case=disponibilidad)
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    for i in range(10):
        caso.ejecutar(TOPICO_INST, {"id": 1, "t": _t(base=base + timedelta(seconds=i)), "v": 1})

    # El primer nivel alto es la línea base; ninguno de los 9 siguientes es un flanco.
    calculador.registrar_impulso.assert_not_called()


def test_cada_flanco_ascendente_cuenta_un_impulso(repo_disp: MagicMock) -> None:
    calculador = MagicMock()
    calculador.determinar_estado.return_value = "PARADA"
    caso = _caso(repo_disp, calculador_cadencia=calculador, disponibilidad_use_case=MagicMock())
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    for i, nivel in enumerate([0, 1, 0, 1]):
        caso.ejecutar(TOPICO_INST, {"id": 1, "t": _t(base=base + timedelta(seconds=i)), "v": nivel})

    assert calculador.registrar_impulso.call_count == 2


def test_nivel_bajo_sostenido_no_cuenta(repo_disp: MagicMock) -> None:
    calculador = MagicMock()
    caso = _caso(repo_disp, calculador_cadencia=calculador, disponibilidad_use_case=MagicMock())
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    for i in range(5):
        caso.ejecutar(TOPICO_INST, {"id": 1, "t": _t(base=base + timedelta(seconds=i)), "v": 0})

    calculador.registrar_impulso.assert_not_called()


def test_potencia_simulada_se_aplica_al_canal_de_produccion_sin_contactor(repo_disp: MagicMock) -> None:
    disponibilidad = MagicMock()
    caso = _caso(
        repo_disp,
        calculador_cadencia=MagicMock(determinar_estado=MagicMock(return_value="MARCHA")),
        disponibilidad_use_case=disponibilidad,
    )
    base = datetime.now(timezone.utc) - timedelta(seconds=30)

    caso.ejecutar(TOPICO_INST, {"id": 1, "t": _t(base=base), "v": 0})
    caso.ejecutar(TOPICO_INST, {"id": 1, "t": _t(base=base + timedelta(seconds=1)), "v": 1})

    disponibilidad.clasificar_lectura.assert_called_once()


# --- Contactor: sin potencia simulada, con estado persistido ---------------------------------------


def test_contactor_no_alimenta_potencia_simulada_y_guarda_solo_cambios(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    calculador = MagicMock()
    disponibilidad = MagicMock()
    cargas = CargasEnMemoria(_contactor(3))
    caso = _caso(
        repo_disp,
        calculador_cadencia=calculador,
        disponibilidad_use_case=disponibilidad,
        repo_cargas=cargas,
        repo_estados=estados,
    )
    base = datetime.now(timezone.utc) - timedelta(seconds=60)

    for i, nivel in enumerate([1, 1, 1, 1, 0, 0, 1]):
        caso.ejecutar(TOPICO_INST, {"id": 3, "t": _t(base=base + timedelta(seconds=i)), "v": nivel})

    calculador.registrar_impulso.assert_not_called()
    disponibilidad.clasificar_lectura.assert_not_called()
    assert [f.valor for f in estados.filas] == [True, False, True]


def test_el_tiempo_guardado_es_el_del_equipo_no_el_de_llegada(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    caso = _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados)
    marca = "2026-11-22T10:00:00.250Z"

    caso.ejecutar(TOPICO_INST, {"id": 3, "t": marca, "v": 1})

    fila = estados.filas[0]
    assert fila.t_utc == datetime(2026, 11, 22, 10, 0, 0, 250000, tzinfo=timezone.utc)


def test_desvio_contra_el_servidor_marca_la_fila_y_avisa(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    logger = MagicMock()
    caso = _caso(
        repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados, logger=logger, desvio_maximo_s=5.0
    )

    caso.ejecutar(TOPICO_INST, {"id": 3, "t": _t(segundos_atras=120), "v": 1})

    assert estados.filas[0].desvio_reloj is True
    logger.warning.assert_any_call(
        "automate_desvio_reloj", dispositivo_id="auto-uuid-1", desvio_s=pytest.approx(120, abs=2)
    )


def test_marca_dentro_del_umbral_no_se_marca(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    caso = _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados, desvio_maximo_s=5.0)

    caso.ejecutar(TOPICO_INST, {"id": 3, "t": _t(segundos_atras=1), "v": 1})

    assert estados.filas[0].desvio_reloj is False


def test_datalogger_se_procesa_en_orden_de_tiempo_aunque_llegue_desordenado(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    caso = _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados)
    base = datetime.now(timezone.utc) - timedelta(seconds=60)
    desordenado = [
        {"id": 3, "t": _t(base=base + timedelta(seconds=10)), "v": 0},
        {"id": 3, "t": _t(base=base), "v": 1},
    ]

    caso.ejecutar(TOPICO_DATALOGGER, desordenado)

    assert [f.valor for f in estados.filas] == [True, False]
    assert all(f.fuente is FuenteEstadoAutomate.DATALOGGER for f in estados.filas)


def test_lectura_atrasada_o_repetida_no_cambia_el_estado_conocido(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    caso = _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados)
    # Marcas con milisegundos: la misma `t` es la misma lectura, no otro flanco.
    base = datetime.now(timezone.utc).replace(microsecond=750_000) - timedelta(seconds=60)

    caso.ejecutar(TOPICO_INST, {"id": 3, "t": _t(base=base + timedelta(seconds=5)), "v": 1})
    caso.ejecutar(TOPICO_INST, {"id": 3, "t": _t(base=base + timedelta(seconds=5)), "v": 0})  # repetida
    caso.ejecutar(TOPICO_INST, {"id": 3, "t": _t(base=base), "v": 0})  # atrasada

    assert [f.valor for f in estados.filas] == [True]


def test_estado_conocido_sobrevive_a_un_caso_de_uso_nuevo(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    base = datetime.now(timezone.utc) - timedelta(seconds=60)
    _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados).ejecutar(
        TOPICO_INST, {"id": 3, "t": _t(base=base), "v": 1}
    )

    # El listener crea un caso de uso por mensaje: el flanco se detecta contra la fila guardada.
    IngestarAutomateUseCase.limpiar_estado()
    _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados).ejecutar(
        TOPICO_INST, {"id": 3, "t": _t(base=base + timedelta(seconds=1)), "v": 1}
    )

    assert [f.valor for f in estados.filas] == [True]  # sin cambio, no se duplica


def test_cadencia_compartida_entre_instancias_acumula_flancos(repo_disp: MagicMock) -> None:
    disponibilidad = MagicMock()
    base = datetime.now(timezone.utc) - timedelta(seconds=60)
    niveles = [0, 1, 0, 1]
    for i, nivel in enumerate(niveles):
        # Una instancia por mensaje, como hace el listener. La cadencia debe sobrevivir.
        _caso(repo_disp, disponibilidad_use_case=disponibilidad).ejecutar(
            TOPICO_INST, {"id": 1, "t": _t(base=base + timedelta(seconds=i)), "v": nivel}
        )

    assert disponibilidad.clasificar_lectura.call_count == 2


# --- Secuencia, conectividad, formato ---------------------------------------------------------------


def test_seq_faltantes_se_registran(repo_disp: MagicMock) -> None:
    logger = MagicMock()
    caso = _caso(repo_disp, logger=logger)
    base = datetime.now(timezone.utc) - timedelta(seconds=60)

    for seq in (1, 2, 5):
        caso.ejecutar(TOPICO_INST, {"id": 2, "t": _t(base=base + timedelta(seconds=seq)), "v": 0, "seq": seq})

    logger.warning.assert_any_call("automate_seq_perdidos", dispositivo_id="auto-uuid-1", faltantes=2)


def test_onoff_solo_registra_y_actualiza_heartbeat(repo_disp: MagicMock) -> None:
    logger = MagicMock()
    estados = EstadosEnMemoria()
    calculador = MagicMock()
    caso = _caso(
        repo_disp,
        logger=logger,
        repo_estados=estados,
        repo_cargas=CargasEnMemoria(_contactor(3)),
        calculador_cadencia=calculador,
    )

    caso.ejecutar(TOPICO_ONOFF, {"t": _t(), "estado": "online"})

    assert estados.filas == []
    calculador.registrar_impulso.assert_not_called()
    repo_disp.actualizar_heartbeat.assert_called()
    logger.info.assert_called_once()
    assert logger.info.call_args.args[0] == "automate_onoff"


def test_canales_analogicos_no_entran_al_flanco_digital(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    caso = _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados)

    # El canal 13 es analógico: no hay contactor posible ahí, y no debe producir estados.
    caso.ejecutar(TOPICO_INST, {"id": 13, "t": _t(), "v": 1})

    assert estados.filas == []


def test_nivel_que_no_es_0_ni_1_se_descarta_con_aviso(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    logger = MagicMock()
    caso = _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados, logger=logger)

    caso.ejecutar(TOPICO_INST, {"id": 3, "t": _t(), "v": 2})

    assert estados.filas == []
    logger.warning.assert_any_call(
        "automate_lectura_invalida", omitidos=0, dispositivo_id="auto-uuid-1", motivo="nivel_o_tiempo", id=3
    )


def test_marca_de_tiempo_ausente_se_descarta_con_aviso(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    caso = _caso(repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados)

    caso.ejecutar(TOPICO_INST, {"id": 3, "v": 1})

    assert estados.filas == []


def test_datetime_sin_zona_se_toma_como_utc() -> None:
    from src.domain.automate.servicios import parsear_marca_de_tiempo

    assert parsear_marca_de_tiempo("2026-11-22T10:00:00") == datetime(2026, 11, 22, 10, 0, tzinfo=timezone.utc)
    assert parsear_marca_de_tiempo(1786000000000) == datetime.fromtimestamp(1786000000, tz=timezone.utc)
    assert parsear_marca_de_tiempo(True) is None


def test_datalogger_con_marcas_viejas_no_marca_desvio_ni_avisa(repo_disp: MagicMock) -> None:
    estados = EstadosEnMemoria()
    logger = MagicMock()
    caso = _caso(
        repo_disp, repo_cargas=CargasEnMemoria(_contactor(3)), repo_estados=estados, logger=logger, desvio_maximo_s=5.0
    )
    # Un corte de horas: el buffer del datalogger trae marcas viejas a propósito.
    hace_dos_horas = datetime.now(timezone.utc) - timedelta(hours=2)

    caso.ejecutar(TOPICO_DATALOGGER, [{"id": 3, "t": _t(base=hace_dos_horas), "v": 1}])

    assert estados.filas[0].desvio_reloj is False
    warnings = [c.args[0] for c in logger.warning.call_args_list if c.args]
    assert "automate_desvio_reloj" not in warnings
