"""tests/unit/test_verdad_nilm_dto.py — Validación del esquema espejo nilm.verdad.v1 (#292).

Verifica paridad contractual total contra el ejemplo de verdad sintética de datamaq-ml.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from src.application.dtos.verdad_nilm_dto import (
    CONTRATO_VERDAD,
    ORIGEN_MEDIDO,
    CalidadVerdadDTO,
    CargaVerdadDTO,
    IntervaloVerdadDTO,
    VentanaVerdadDTO,
    VerdadIntervalosDTO,
)


def test_valida_ejemplo_sintetico_de_datamaq_ml():
    ejemplo_path = Path("/home/agustin/proyectos_software/datamaq/datamaq-ml/docs/ejemplos/verdad_sintetica.json")
    if not ejemplo_path.exists():
        pytest.skip("No se encontró el archivo verdad_sintetica.json en datamaq-ml")

    data = json.loads(ejemplo_path.read_text(encoding="utf-8"))
    dto = VerdadIntervalosDTO.model_validate(data)

    assert dto.contrato == CONTRATO_VERDAD
    assert dto.fecha_local == date(2026, 9, 1)
    assert len(dto.cargas) == 2
    assert dto.cargas[0].nombre == "Carga 90 kW"
    assert dto.cargas[0].intervalos[0].origen == ORIGEN_MEDIDO
    assert dto.medidor.calidad_efectiva.estado == "OK"


def test_rechaza_campos_extra_en_esquema_estricto():
    with pytest.raises(ValueError):
        VentanaVerdadDTO.model_validate(
            {
                "desde": "2026-09-01T03:00:00Z",
                "hasta": "2026-09-02T03:00:00Z",
                "campo_extra": "no_permitido",
            }
        )


def test_rechaza_intervalos_solapados():
    desde = datetime(2026, 9, 1, 3, 0, tzinfo=timezone.utc)
    t1 = desde + timedelta(hours=2)
    t2 = desde + timedelta(hours=4)
    t3 = desde + timedelta(hours=3)
    t4 = desde + timedelta(hours=5)

    inv1 = IntervaloVerdadDTO(inicio_utc=t1, fin_utc=t2, horas=2.0)
    inv2 = IntervaloVerdadDTO(inicio_utc=t3, fin_utc=t4, horas=2.0)

    with pytest.raises(ValueError, match="solapados"):
        CargaVerdadDTO(nombre="Motor 1", intervalos=[inv1, inv2])


def test_calidad_valida_coherencia_motivos():
    # OK no debe llevar motivos
    with pytest.raises(ValueError, match="un día OK no lleva motivos"):
        CalidadVerdadDTO(estado="OK", motivos=["desvio_reloj"])

    # DUDOSA debe llevar motivos
    with pytest.raises(ValueError, match="tiene que decir por qué"):
        CalidadVerdadDTO(estado="DUDOSA", motivos=[])

    calidad = CalidadVerdadDTO(estado="DUDOSA", motivos=["desvio_reloj"], cobertura_pct=85.0)
    assert calidad.cobertura_pct == 85.0
