"""tests/unit/test_renovar_tiempo_real_medidores.py — Renovación de tiempo real acotada a quien mira en vivo (#15, #92)."""

from datetime import datetime, timedelta, timezone
from typing import Any

from src.application.use_cases.renovar_tiempo_real_medidores import (
    SEGUNDOS_TIEMPO_REAL,
    RenovarTiempoRealMedidoresUseCase,
)
from src.domain.telemetria.entities import Dispositivo
from src.domain.telemetria.servicios.alcance_tiempo_real import (
    VENTANA_RECEPCION_RECIENTE_S,
    AlcanceTiempoReal,
)
from src.domain.telemetria.servicios.limitador_rafaga import LimitadorRafagaService
from src.domain.telemetria.value_objects import MacAddress

AHORA = datetime(2026, 10, 11, 21, 0, tzinfo=timezone.utc)
RECIENTE = AHORA - timedelta(seconds=90)
CAIDO = AHORA - timedelta(seconds=VENTANA_RECEPCION_RECIENTE_S + 1)


def _disp(id_: str, mac: str, visto: datetime | None = RECIENTE) -> Dispositivo:
    return Dispositivo(id=id_, device_uid=MacAddress(mac), nombre=id_, visto_por_ultima_vez=visto)


class _RepoDisp:
    def __init__(self, dispositivos: list[Dispositivo]) -> None:
        self.dispositivos = dispositivos
        self.por_uid = {d.device_uid.valor: d for d in dispositivos if d.device_uid}

    def obtener_por_uid(self, uid: MacAddress, medidor_id: int = 0) -> Dispositivo | None:
        return self.por_uid.get(uid.valor)

    def listar(self, planta_id: str | None = None, organizacion_id: str | None = None) -> list[Dispositivo]:
        return list(self.dispositivos)


class _Comando:
    def __init__(self, resultado: bool = True) -> None:
        self.resultado = resultado
        self.enviados: list[tuple[str, int]] = []

    def activar_rafaga(self, device_uid: str, segundos: int) -> bool:
        self.enviados.append((device_uid, segundos))
        return self.resultado


def _repo() -> _RepoDisp:
    return _RepoDisp(
        [
            _disp("a1", "AAAAAAAAAA01"),
            _disp("a2", "AAAAAAAAAA02", visto=CAIDO),
            _disp("b1", "BBBBBBBBBB01"),
            _disp("x1", "CCCCCCCCCC01"),
        ]
    )


def _ejecutar(
    alcance: AlcanceTiempoReal,
    repo: _RepoDisp | None = None,
    comando: _Comando | None = None,
    limitador: LimitadorRafagaService | None = None,
    ahora: datetime = AHORA,
) -> Any:
    repo = repo or _repo()
    comando = comando or _Comando()
    resultado = RenovarTiempoRealMedidoresUseCase(repo, comando, limitador=limitador).ejecutar(alcance, ahora)
    return resultado, repo, comando


# --- Tests de Aplicación (#92) ---


def test_renovacion_solo_de_suscriptos():
    """`RenovarTiempoRealMedidoresUseCase` con alcance suscripto renueva únicamente los dispositivos solicitados (#92)."""
    alcance = AlcanceTiempoReal(dispositivos=frozenset({"AAAAAAAAAA01"}))
    resultado, _repo, comando = _ejecutar(alcance)

    assert comando.enviados == [("AAAAAAAAAA01", SEGUNDOS_TIEMPO_REAL)]
    assert resultado.renovados == 1
    assert resultado.omitidos_sin_recepcion_reciente == 0


def test_reconexion_en_bucle_respeta_tope():
    """10 suscripciones en 60 s sobre A: como máximo N=2 comandos enviados (specs/rafaga-por-cliente-y-tope.md §6)."""
    limitador = LimitadorRafagaService(ventana_segundos=60.0, max_renovaciones=2)
    repo = _repo()
    comando = _Comando()
    alcance = AlcanceTiempoReal(dispositivos=frozenset({"AAAAAAAAAA01"}))

    resultados = []
    # 10 intentos dentro de los 60 segundos
    for i in range(10):
        t = AHORA + timedelta(seconds=i * 5)
        res, _, _ = _ejecutar(alcance, repo=repo, comando=comando, limitador=limitador, ahora=t)
        resultados.append(res)

    assert len(comando.enviados) == 2
    assert comando.enviados == [("AAAAAAAAAA01", 120), ("AAAAAAAAAA01", 120)]
    assert sum(r.renovados for r in resultados) == 2
    assert sum(r.omitidos_por_tope for r in resultados) == 8


def test_dispositivo_sin_recepcion_reciente_no_se_renueva():
    """Un medidor suscripto pero caído no envía comando de ráfaga."""
    alcance = AlcanceTiempoReal(dispositivos=frozenset({"AAAAAAAAAA02"}))
    resultado, _, comando = _ejecutar(alcance)

    assert comando.enviados == []
    assert resultado.renovados == 0
    assert resultado.omitidos_sin_recepcion_reciente == 1


def test_alcance_vacio_no_consulta_ni_publica():
    resultado, _, comando = _ejecutar(AlcanceTiempoReal())
    assert comando.enviados == []
    assert resultado.renovados == 0


def test_comando_no_publicado_no_cuenta_como_renovado():
    alcance = AlcanceTiempoReal(dispositivos=frozenset({"BBBBBBBBBB01"}))
    resultado, _, comando = _ejecutar(alcance, comando=_Comando(resultado=False))
    assert len(comando.enviados) == 1
    assert resultado.renovados == 0
