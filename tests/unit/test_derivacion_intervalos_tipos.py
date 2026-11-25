"""tests/unit/test_derivacion_intervalos_tipos.py — Tipos de la derivación de intervalos (issue #292, punto B)."""

from datetime import datetime, timedelta, timezone

import pytest

from src.domain.automate.derivacion_intervalos import IntervaloMarcha, PoliticaDerivacion

T0 = datetime(2026, 11, 22, 13, 0, tzinfo=timezone.utc)


def test_politica_por_defecto_es_un_segundo_de_rebote() -> None:
    assert PoliticaDerivacion().rebote_min_s == 1.0


def test_politica_rechaza_rebote_negativo() -> None:
    with pytest.raises(ValueError):
        PoliticaDerivacion(rebote_min_s=-0.1)


def test_intervalo_tiene_duracion() -> None:
    intervalo = IntervaloMarcha(inicio_utc=T0, fin_utc=T0 + timedelta(minutes=5))
    assert intervalo.duracion == timedelta(minutes=5)


def test_intervalo_no_admite_fin_anterior_o_igual_al_inicio() -> None:
    with pytest.raises(ValueError):
        IntervaloMarcha(inicio_utc=T0, fin_utc=T0)
    with pytest.raises(ValueError):
        IntervaloMarcha(inicio_utc=T0, fin_utc=T0 - timedelta(seconds=1))


def test_intervalo_exige_zona_horaria() -> None:
    with pytest.raises(ValueError):
        IntervaloMarcha(inicio_utc=datetime(2026, 11, 22, 13, 0), fin_utc=T0 + timedelta(seconds=1))
