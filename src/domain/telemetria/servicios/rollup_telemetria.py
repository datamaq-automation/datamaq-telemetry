"""src/domain/telemetria/servicios/rollup_telemetria.py — Servicio de downsampling Warm (#355)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone

from src.domain.telemetria.ports_cqrs import LecturaAnaliticaPlana
from src.domain.telemetria.ports_warm import RollupTelemetriaPunto

GRANULARIDADES_WARM = frozenset({"1h", "1d"})
UMBRAL_HOT_DIAS = 30
UMBRAL_WARM_HORARIA_DIAS = 90


def _truncar_bucket(ts: datetime, granularidad: str) -> datetime:
    ts_utc = ts.astimezone(timezone.utc) if ts.tzinfo is not None else ts.replace(tzinfo=timezone.utc)
    if granularidad == "1h":
        return ts_utc.replace(minute=0, second=0, microsecond=0)
    if granularidad == "1d":
        return ts_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    raise ValueError(f"Granularidad Warm inválida: '{granularidad}'. Permitidas: {sorted(GRANULARIDADES_WARM)}")


def _duracion_bucket_horas(granularidad: str) -> float:
    return 1.0 if granularidad == "1h" else 24.0


class RollupTelemetriaService:
    """Servicio de dominio puro para downsampling idempotente y enrutamiento Hot/Warm."""

    @staticmethod
    def seleccionar_capa_lectura(
        desde: datetime,
        hasta: datetime,
        ahora: datetime | None = None,
    ) -> str:
        """Selecciona capa de consulta según antigüedad/amplitud de ventana temporal.

        - Ventana dentro de los últimos 30 días -> HOT (raw).
        - Entre 30 y 90 días -> WARM_1H (rollups horarios).
        - Más de 90 días -> WARM_1D (rollups diarios).
        """
        ref = ahora or datetime.now(timezone.utc)
        ref_utc = ref.astimezone(timezone.utc) if ref.tzinfo is not None else ref.replace(tzinfo=timezone.utc)
        desde_utc = desde.astimezone(timezone.utc) if desde.tzinfo is not None else desde.replace(tzinfo=timezone.utc)
        _ = hasta
        antiguedad = ref_utc - desde_utc
        if antiguedad <= timedelta(days=UMBRAL_HOT_DIAS):
            return "HOT"
        if antiguedad <= timedelta(days=UMBRAL_WARM_HORARIA_DIAS):
            return "WARM_1H"
        return "WARM_1D"

    @staticmethod
    def agregar_lecturas_a_rollups(
        lecturas: Sequence[LecturaAnaliticaPlana],
        granularidad: str = "1h",
    ) -> list[RollupTelemetriaPunto]:
        """Agrupa lecturas planas por ventana temporal calculando P_avg, P_max, kWh_sum y FP_avg."""
        if granularidad not in GRANULARIDADES_WARM:
            raise ValueError(f"Granularidad Warm inválida: '{granularidad}'.")
        if not lecturas:
            return []

        grupos: dict[tuple[str, datetime], list[LecturaAnaliticaPlana]] = defaultdict(list)
        for lectura in lecturas:
            bucket = _truncar_bucket(lectura.registrado_en, granularidad)
            grupos[(lectura.dispositivo_id, bucket)].append(lectura)

        horas_bucket = _duracion_bucket_horas(granularidad)
        resultado: list[RollupTelemetriaPunto] = []
        for (device_id, bucket), items in sorted(grupos.items(), key=lambda par: (par[0][0], par[0][1])):
            potencias = [float(i.potencia_activa_total_w) for i in items if i.potencia_activa_total_w is not None]
            fps = [float(i.factor_potencia_total) for i in items if i.factor_potencia_total is not None]
            p_avg = sum(potencias) / len(potencias) if potencias else 0.0
            p_max = max(potencias) if potencias else 0.0
            kwh_sum = (p_avg / 1000.0) * horas_bucket
            fp_avg = (sum(fps) / len(fps)) if fps else None
            resultado.append(
                RollupTelemetriaPunto(
                    device_id=device_id,
                    granularidad=granularidad,
                    bucket_inicio=bucket,
                    p_avg_w=round(p_avg, 4),
                    p_max_w=round(p_max, 4),
                    kwh_sum=round(kwh_sum, 6),
                    fp_avg=round(fp_avg, 4) if fp_avg is not None else None,
                    muestras=len(items),
                )
            )
        return resultado
