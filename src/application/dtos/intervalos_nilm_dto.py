"""src/application/dtos/intervalos_nilm_dto.py — Contrato `nilm.intervalos.v1`: JSON de datamaq-ml a telemetry.

Forma fijada por datamaq-ml (su test de contrato fija las claves): un archivo por medidor y
día argentino, con los intervalos agrupados por carga. Los campos desconocidos se rechazan
(`extra="forbid"`): un campo de más tiene que romper la importación, no perderse.

`load_id` puede venir nulo (catálogo de firmas de datamaq-ml). La importación no inventa
cargas: esos grupos se omiten y se cuentan (ver `ImportarIntervalosNilmUseCase`).
"""

from datetime import date, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from src.domain.cargas.ventana_diaria import ventana_dia_argentina

CONTRATO_INTERVALOS_NILM = "nilm.intervalos.v1"
TOLERANCIA_HORAS = 1.0 / 3600.0  # 1 s; `horas` viene redondeado a 4 decimales


class VentanaNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    desde: AwareDatetime
    hasta: AwareDatetime


class MedidorNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(min_length=1, max_length=36)
    etiqueta_ml: str = Field(min_length=1, max_length=120)
    ultima_lectura_utc: AwareDatetime | None = None


class IntervaloNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inicio_utc: AwareDatetime
    fin_utc: AwareDatetime
    horas: float = Field(ge=0)
    energia_kwh_medida: float = Field(ge=0)
    potencia_media_kw: float = Field(ge=0)
    delta_reactiva_kvar: float | None = None
    confianza: float = Field(ge=0, le=1)
    origen: Literal["INFERIDA"]

    @model_validator(mode="after")
    def _validar_tiempos(self) -> "IntervaloNilmDTO":
        if self.fin_utc <= self.inicio_utc:
            raise ValueError("fin_utc debe ser posterior a inicio_utc")
        real_horas = (self.fin_utc - self.inicio_utc).total_seconds() / 3600.0
        if abs(real_horas - self.horas) > TOLERANCIA_HORAS:
            raise ValueError(f"horas ({self.horas}) no coincide con fin_utc - inicio_utc ({real_horas:.4f} h)")
        return self


class CargaNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    load_id: str | None = Field(default=None, min_length=1, max_length=36)
    nombre: str = Field(min_length=1, max_length=120)
    intervalos: list[IntervaloNilmDTO] = Field(default_factory=list)


class ContratoIntervalosNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contrato: Literal["nilm.intervalos.v1"]
    generado_en_utc: AwareDatetime
    fecha_local: date
    zona_horaria: Literal["America/Argentina/Buenos_Aires"]
    ventana_utc: VentanaNilmDTO
    medidor: MedidorNilmDTO
    cargas: list[CargaNilmDTO] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validar_contrato(self) -> "ContratoIntervalosNilmDTO":
        desde, hasta = ventana_dia_argentina(self.fecha_local)
        if self.ventana_utc.desde != desde or self.ventana_utc.hasta != hasta:
            raise ValueError(
                f"ventana_utc no corresponde al día {self.fecha_local.isoformat()}: "
                f"se esperaba [{desde.isoformat()}, {hasta.isoformat()})"
            )

        ultima: datetime | None = self.medidor.ultima_lectura_utc
        if ultima is not None and not (desde <= ultima < hasta):
            raise ValueError("ultima_lectura_utc queda fuera de la ventana del día")

        vistos: set[tuple[datetime, datetime]] = set()
        for carga in self.cargas:
            for intervalo in carga.intervalos:
                if intervalo.inicio_utc < desde or intervalo.fin_utc > hasta:
                    raise ValueError(f"intervalo fuera de la ventana del día: {intervalo.inicio_utc.isoformat()}")
                clave = (intervalo.inicio_utc, intervalo.fin_utc)
                if clave in vistos:
                    # La tabla receptora es UNIQUE por (dispositivo, inicio, fin): dos cargas
                    # no pueden compartir la misma ventana exacta en un medidor.
                    raise ValueError(f"ventana repetida en el archivo: {intervalo.inicio_utc.isoformat()}")
                vistos.add(clave)
        return self
