"""tests/unit/test_nombre_archivo_mediciones.py — Nombre de archivo que espera datamaq-ml."""

from datetime import date

from src.application.mappers.csv_lecturas_nilm_mapper import nombre_archivo_mediciones


def test_nombre_es_device_id_guion_bajo_fecha_csv() -> None:
    nombre = nombre_archivo_mediciones("a01b1642-ed29-4c3e-a793-f57de09504f8", date(2026, 11, 21))

    assert nombre == "a01b1642-ed29-4c3e-a793-f57de09504f8_2026-11-21.csv"
