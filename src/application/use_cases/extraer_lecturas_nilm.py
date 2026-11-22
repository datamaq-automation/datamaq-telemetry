"""src/application/use_cases/extraer_lecturas_nilm.py — Extracción diaria de lecturas para desagregación.

Entrega, para un medidor y un día argentino, las lecturas confiables con P, Q y (si la
hay en ese instante) la energía acumulada. Es el primer paso del pipeline NILM: esto
extrae, `datamaq-ml` desagrega, y la importación vuelve a telemetry.

No trunca nunca en silencio: pide una fila más que el máximo y, si vuelve con ella,
falla con `LecturasExcedenLimiteError`.
"""

from dataclasses import dataclass
from datetime import date, datetime

from src.domain.cargas.exceptions import LecturasExcedenLimiteError
from src.domain.cargas.ports import RepositorioEnergiaAcumuladaPort, RepositorioSeriePotenciaPort
from src.domain.cargas.ventana_diaria import ventana_dia_argentina

MAX_FILAS_POR_DIA = 500_000


@dataclass(frozen=True)
class FilaLecturaNilm:
    instante: datetime
    potencia_kw: float
    reactiva_kvar: float | None
    energia_kwh: float | None


class ExtraerLecturasDiaUseCase:
    def __init__(
        self,
        serie: RepositorioSeriePotenciaPort,
        energia: RepositorioEnergiaAcumuladaPort,
        max_filas: int = MAX_FILAS_POR_DIA,
    ) -> None:
        if max_filas < 1:
            raise ValueError("max_filas debe ser al menos 1.")
        self.serie = serie
        self.energia = energia
        self.max_filas = max_filas

    def ejecutar(self, dispositivo_id: str, fecha: date) -> list[FilaLecturaNilm]:
        desde, hasta = ventana_dia_argentina(fecha)

        # Se pide una fila de más: si vuelve con ella, el día excede el máximo.
        lecturas = self.serie.listar_serie_potencia(dispositivo_id, desde, hasta, limite=self.max_filas + 1)
        lecturas = [lectura for lectura in lecturas if lectura.momento < hasta]
        if len(lecturas) > self.max_filas:
            raise LecturasExcedenLimiteError(
                f"El día {fecha.isoformat()} del dispositivo {dispositivo_id} supera {self.max_filas} lecturas."
            )

        acumulada = self.energia.listar_energia_acumulada_kwh(dispositivo_id, desde, hasta)
        return [
            FilaLecturaNilm(
                instante=lectura.momento,
                potencia_kw=lectura.potencia_w / 1000.0,
                reactiva_kvar=(lectura.potencia_reactiva_var / 1000.0)
                if lectura.potencia_reactiva_var is not None
                else None,
                energia_kwh=acumulada.get(lectura.momento),
            )
            for lectura in lecturas
        ]
