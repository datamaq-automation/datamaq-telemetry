"""tests/helpers/automate.py — Builders compartidos para tests de Automate (#388)."""

from datetime import datetime, timedelta, timezone

from src.domain.cargas.entities import Carga

MEDIDOR_CASA = "d48c49f0-3564-4000-8000-000000000001"


def contactor_de_prueba(canal: int = 3) -> Carga:
    return Carga(
        id=f"motor-{canal}",
        dispositivo_id="medidor",
        nombre=f"Motor {canal}",
        automate_device_id="auto-uuid-1",
        canal_entrada=canal,
    )


def instante_automate(segundos_atras: float = 0.5, base: datetime | None = None) -> str:
    instante = (base or datetime.now(timezone.utc)) - timedelta(seconds=segundos_atras)
    return instante.isoformat(timespec="milliseconds").replace("+00:00", "Z")
