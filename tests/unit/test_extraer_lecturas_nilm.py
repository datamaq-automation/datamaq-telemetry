"""tests/unit/test_extraer_lecturas_nilm.py — Extracción diaria de lecturas para NILM, con repos en memoria."""

from datetime import date, datetime, timedelta, timezone

import pytest

from src.application.mappers.csv_lecturas_nilm_mapper import CABECERA_CSV_NILM, formatear_csv_lecturas_nilm
from src.application.use_cases.extraer_lecturas_nilm import ExtraerLecturasDiaUseCase, FilaLecturaNilm
from src.domain.cargas.exceptions import LecturasExcedenLimiteError
from src.domain.cargas.ventana_diaria import ventana_dia_argentina
from src.domain.telemetria.value_objects import LecturaPotenciaTemporal

DISPOSITIVO = "a01b1642-ed29-4c3e-a793-f57de09504f8"
DIA = date(2026, 11, 21)
DESDE = datetime(2026, 11, 21, 3, 0, tzinfo=timezone.utc)
HASTA = datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc)


class SerieEnMemoria:
    def __init__(self, lecturas: list[LecturaPotenciaTemporal]) -> None:
        self.lecturas = lecturas
        self.llamadas: list[dict] = []

    def listar_serie_potencia(self, dispositivo_id, desde, hasta=None, limite=None):
        self.llamadas.append({"dispositivo_id": dispositivo_id, "desde": desde, "hasta": hasta, "limite": limite})
        filas = [lec for lec in self.lecturas if lec.momento >= desde and (hasta is None or lec.momento <= hasta)]
        return filas[:limite] if limite is not None else filas


class EnergiaEnMemoria:
    def __init__(self, acumulada: dict[datetime, float]) -> None:
        self.acumulada = acumulada

    def listar_energia_acumulada_kwh(self, dispositivo_id, desde, hasta):
        return {k: v for k, v in self.acumulada.items() if desde <= k <= hasta}


def _lectura(minuto: int, potencia_w: float = 1500.0, reactiva_var: float | None = 300.0) -> LecturaPotenciaTemporal:
    return LecturaPotenciaTemporal(
        momento=DESDE + timedelta(minutes=minuto),
        potencia_w=potencia_w,
        potencia_reactiva_var=reactiva_var,
        factor_potencia=None,
    )


def test_ventana_del_dia_argentino_es_semiabierta_en_utc() -> None:
    assert ventana_dia_argentina(DIA) == (DESDE, HASTA)


def test_pide_el_limite_mas_uno_y_excluye_la_lectura_en_hasta() -> None:
    serie = SerieEnMemoria([_lectura(0), _lectura(5), HASTA_LECTURA])
    uc = ExtraerLecturasDiaUseCase(serie, EnergiaEnMemoria({}), max_filas=10)

    filas = uc.ejecutar(DISPOSITIVO, DIA)

    assert serie.llamadas[0]["limite"] == 11
    assert serie.llamadas[0]["desde"] == DESDE and serie.llamadas[0]["hasta"] == HASTA
    assert [f.instante for f in filas] == [DESDE, DESDE + timedelta(minutes=5)]


HASTA_LECTURA = LecturaPotenciaTemporal(
    momento=datetime(2026, 11, 22, 3, 0, tzinfo=timezone.utc),
    potencia_w=1.0,
    potencia_reactiva_var=None,
    factor_potencia=None,
)


def test_convierte_w_a_kw_y_var_a_kvar() -> None:
    uc = ExtraerLecturasDiaUseCase(SerieEnMemoria([_lectura(0, 1500.0, 300.0)]), EnergiaEnMemoria({}))

    (fila,) = uc.ejecutar(DISPOSITIVO, DIA)

    assert fila.potencia_kw == pytest.approx(1.5)
    assert fila.reactiva_kvar == pytest.approx(0.3)


def test_reactiva_ausente_queda_none_y_no_cero() -> None:
    uc = ExtraerLecturasDiaUseCase(SerieEnMemoria([_lectura(0, reactiva_var=None)]), EnergiaEnMemoria({}))

    (fila,) = uc.ejecutar(DISPOSITIVO, DIA)

    assert fila.reactiva_kvar is None


def test_anexa_energia_acumulada_solo_en_el_instante_coincidente() -> None:
    serie = SerieEnMemoria([_lectura(0), _lectura(5)])
    energia = EnergiaEnMemoria({DESDE: 1234.5})
    uc = ExtraerLecturasDiaUseCase(serie, energia)

    filas = uc.ejecutar(DISPOSITIVO, DIA)

    assert filas[0].energia_kwh == 1234.5
    assert filas[1].energia_kwh is None


def test_exactamente_el_maximo_no_falla() -> None:
    serie = SerieEnMemoria([_lectura(m) for m in range(3)])
    uc = ExtraerLecturasDiaUseCase(serie, EnergiaEnMemoria({}), max_filas=3)

    assert len(uc.ejecutar(DISPOSITIVO, DIA)) == 3


def test_superar_el_maximo_falla_en_vez_de_truncar() -> None:
    serie = SerieEnMemoria([_lectura(m) for m in range(5)])
    uc = ExtraerLecturasDiaUseCase(serie, EnergiaEnMemoria({}), max_filas=3)

    with pytest.raises(LecturasExcedenLimiteError):
        uc.ejecutar(DISPOSITIVO, DIA)


def test_max_filas_debe_ser_positivo() -> None:
    with pytest.raises(ValueError):
        ExtraerLecturasDiaUseCase(SerieEnMemoria([]), EnergiaEnMemoria({}), max_filas=0)


def test_csv_tiene_cabecera_utc_y_vacios_para_ausentes() -> None:
    filas = [
        FilaLecturaNilm(instante=DESDE, potencia_kw=1.5, reactiva_kvar=None, energia_kwh=1234.5),
        FilaLecturaNilm(instante=DESDE + timedelta(minutes=5), potencia_kw=0.0, reactiva_kvar=0.25, energia_kwh=None),
    ]

    lineas = list(formatear_csv_lecturas_nilm(filas))

    assert lineas[0] == CABECERA_CSV_NILM + "\n"
    assert lineas[1] == "2026-11-21T03:00:00Z,1.500,,1234.5000\n"
    assert lineas[2] == "2026-11-21T03:05:00Z,0.000,0.250,\n"
