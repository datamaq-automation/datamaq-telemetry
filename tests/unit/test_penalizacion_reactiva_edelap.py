"""tests/unit/test_penalizacion_reactiva_edelap.py.

Penalización reactiva EDELAP T5M12 con el régimen 1992 (tg phi <= 0,62 => 0; mayor => sin precio).

Los valores son inventados (Tg. Fi. por bloque, punta/valle/resto): dos períodos bajo el límite, sin cargo
reactivo, y un caso "sin precio" (0,63) justo por encima.
"""

from decimal import Decimal

from src.adapters.gateways.in_memory_parametros_regulatorios import RepositorioParametrosRegulatoriosEnMemoria
from src.domain.telemetria.tarifas_distribuidora import (
    MOTIVO_REACTIVA_NO_VERIFICADA,
    calcular_penalizacion_reactiva_edelap,
)

REPO = RepositorioParametrosRegulatoriosEnMemoria()
LIMITE_TG_FI_REGIMEN_1992 = REPO.limite_tg_fi_regimen_1992("EDELAP", "T5M12")


def test_2024_08_tg_fi_bajo_limite_da_penalizacion_cero():
    penalizacion = calcular_penalizacion_reactiva_edelap(
        periodo="2024-08",
        fuente_archivo="Cliente Beta - EDELAP/2024-08.pdf",
        tg_fi_por_bloque=(Decimal("0.410"), Decimal("0.450"), Decimal("0.420")),
        limite_tg_fi=LIMITE_TG_FI_REGIMEN_1992,
    )

    assert penalizacion.importe_ars == Decimal("0.00")
    assert penalizacion.motivo_sin_precio is None
    assert penalizacion.distribuidora == "EDELAP"
    assert penalizacion.tarifa == "T5M12"
    assert penalizacion.periodo == "2024-08"
    assert penalizacion.fuente_archivo == "Cliente Beta - EDELAP/2024-08.pdf"
    assert penalizacion.tg_fi_maximo == Decimal("0.450")


def test_2023_12_tg_fi_bajo_limite_da_penalizacion_cero():
    penalizacion = calcular_penalizacion_reactiva_edelap(
        periodo="2023-12",
        fuente_archivo="Cliente Beta - EDELAP/2023-12.pdf",
        tg_fi_por_bloque=(Decimal("0.500"), Decimal("0.510"), Decimal("0.490")),
        limite_tg_fi=LIMITE_TG_FI_REGIMEN_1992,
    )

    assert penalizacion.importe_ars == Decimal("0.00")
    assert penalizacion.motivo_sin_precio is None


def test_tg_fi_superior_al_limite_queda_sin_precio_con_motivo():
    penalizacion = calcular_penalizacion_reactiva_edelap(
        periodo="2025-01",
        fuente_archivo="sintético (tg phi sobre el límite)",
        tg_fi_por_bloque=(Decimal("0.63"), Decimal("0.50"), Decimal("0.40")),
        limite_tg_fi=LIMITE_TG_FI_REGIMEN_1992,
    )

    assert penalizacion.importe_ars is None
    assert penalizacion.motivo_sin_precio == MOTIVO_REACTIVA_NO_VERIFICADA
    assert penalizacion.motivo_sin_precio == "tarifa reactiva no verificada"


def test_tg_fi_exactamente_en_el_limite_cuenta_como_bajo_limite():
    assert LIMITE_TG_FI_REGIMEN_1992 == Decimal("0.62")

    penalizacion = calcular_penalizacion_reactiva_edelap(
        periodo="2025-01",
        fuente_archivo="sintético (en el límite)",
        tg_fi_por_bloque=(Decimal("0.62"),),
        limite_tg_fi=LIMITE_TG_FI_REGIMEN_1992,
    )

    assert penalizacion.importe_ars == Decimal("0.00")
