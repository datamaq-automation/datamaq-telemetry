"""tests/unit/test_disponibilidad_ramas.py — Tests unitarios directos para ramas de src/domain/disponibilidad/servicios/ (#479)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from src.domain.disponibilidad.servicios.dinamica_potencia import (
    clasificar_naturaleza,
    deltas_potencia_validos,
)
from src.domain.disponibilidad.servicios.estacionariedad import evaluar_estacionariedad
from src.domain.disponibilidad.servicios.histograma_log import (
    construir_bins_log,
    detectar_picos_locales,
    estimar_epsilon,
    percentil,
)
from src.domain.disponibilidad.servicios.persistencia_modal import (
    barrer_ancho_banda,
    persistencia_de_modas,
    seleccionar_modas,
)
from src.domain.disponibilidad.servicios.segmentador_regimenes import SegmentadorRegimenesService
from src.domain.disponibilidad.value_objects import NaturalezaRegimen, RegimenOperacion
from src.domain.telemetria.value_objects import LecturaPotenciaTemporal


def _lecturas_temporales(potencias: list[float], paso_s: int = 10) -> list[LecturaPotenciaTemporal]:
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        LecturaPotenciaTemporal(momento=base + timedelta(seconds=i * paso_s), potencia_w=p)
        for i, p in enumerate(potencias)
    ]


def test_histograma_log_ramas_borde():
    assert percentil([], 0.5) == 0.0
    assert estimar_epsilon([10.0, 20.0], piso_resolucion_w=0.5, epsilon_minimo_w=0.01) == 0.5
    bordes, conteos = construir_bins_log([100.0, 100.0, 100.0], num_bins=5, eps_w=0.01)
    assert len(bordes) == 2
    assert conteos == [3]
    assert detectar_picos_locales([1.0, 5.0, 2.0, 4.0, 4.0, 1.0]) == [1, 3]


def test_dinamica_potencia_ramas_borde():
    assert deltas_potencia_validos([]) == []
    lecturas = _lecturas_temporales([100.0, 120.0, 140.0], paso_s=10)
    tasas = deltas_potencia_validos(lecturas)
    assert len(tasas) == 2

    reg1 = RegimenOperacion(
        indice=0,
        potencia_tipica_w=10.0,
        limite_inferior_w=0.0,
        limite_superior_w=50.0,
        masa=0.5,
        mediana_w=10.0,
        mad_w=1.0,
        persistencia=1.0,
    )
    reg2 = RegimenOperacion(
        indice=1,
        potencia_tipica_w=200.0,
        limite_inferior_w=50.0,
        limite_superior_w=300.0,
        masa=0.5,
        mediana_w=200.0,
        mad_w=2.0,
        persistencia=1.0,
    )
    assert clasificar_naturaleza([], tasas, 10.0) == []
    assert clasificar_naturaleza([reg1], [], 10.0) == [reg1]

    # Solo reg2 tiene tasas; reg1 queda sin tasas propias (rama `if not propias`)
    clasificados = clasificar_naturaleza([reg1, reg2], [(150.0, 1.0)], cadencia_s=10.0)
    assert clasificados[0].variacion_mediana_w_s is None
    assert clasificados[1].naturaleza == NaturalezaRegimen.ESTABLE


def test_persistencia_modal_ramas_borde():
    assert persistencia_de_modas([]) == {}
    # Vecinos que pertenecen a la misma componente (rama `raiz not in raices` falsa)
    pers = persistencia_de_modas([1.0, 4.0, 3.0, 3.0, 4.0, 1.0])
    assert len(pers) >= 2
    assert seleccionar_modas([], 0.1) == []
    assert seleccionar_modas([5.0, 5.0, 5.0], 0.1) == []

    diag = barrer_ancho_banda([1, 5, 1], 0.1, ventanas_barrido=())
    assert diag.num_modas_estable == 0
    assert diag.es_multimodal_confiable is False


def test_estacionariedad_ramas_borde():
    pocas = _lecturas_temporales([100.0] * 5)
    diag_pocas = evaluar_estacionariedad(pocas, analizar_fn=lambda *a, **kw: SimpleNamespace(regimenes=[]))
    assert diag_pocas.es_estacionario is True
    assert diag_pocas.desplazamiento_maximo_relativo is None

    # Segunda subventana devuelve lista vacía de regímenes (rama `if not siguientes: continue`)
    llamadas = {"n": 0}

    def _analizar_alterno(*_args, **_kwargs):
        llamadas["n"] += 1
        if llamadas["n"] == 1:
            return SimpleNamespace(regimenes=[SimpleNamespace(potencia_tipica_w=100.0)])
        return SimpleNamespace(regimenes=[])

    suficientes = _lecturas_temporales([100.0] * 40)
    diag_vacio = evaluar_estacionariedad(
        suficientes,
        analizar_fn=_analizar_alterno,
        num_subventanas=2,
        min_lecturas=10,
    )
    assert diag_vacio.es_estacionario is True
    assert diag_vacio.desplazamiento_maximo_w == 0.0


def test_segmentador_regimenes_ramas_borde():
    assert SegmentadorRegimenesService._armar_regimenes([10.0], [10.0, 10.0], [1.0], [], {}) == []

    # Timestamps duplicados -> cadencia None (rama `if cadencia:` falsa)
    ahora = datetime(2026, 1, 1, tzinfo=timezone.utc)
    mismo_instante = [LecturaPotenciaTemporal(momento=ahora, potencia_w=float(p)) for p in ([10.0] * 15 + [500.0] * 15)]
    seg_serie = SegmentadorRegimenesService.analizar_serie(mismo_instante)
    assert seg_serie.cadencia_mediana_s is None

    # Wrappers públicos segmentar y segmentar_con_transiciones
    potencias = [10.0] * 25 + [500.0] * 25
    regs = SegmentadorRegimenesService.segmentar(potencias, con_barrido=False)
    assert len(regs) >= 1

    lecturas = _lecturas_temporales(potencias, paso_s=10)
    regs_trans = SegmentadorRegimenesService.segmentar_con_transiciones(lecturas)
    assert len(regs_trans) >= 1
