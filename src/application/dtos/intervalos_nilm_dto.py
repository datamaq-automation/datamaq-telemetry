"""src/application/dtos/intervalos_nilm_dto.py — Contrato `nilm.intervalos.v1`: JSON de datamaq-ml a telemetry.

Un archivo por medidor y día argentino. Los nombres de campos siguen el DTO de salida de
datamaq-ml (`nombre`, `inicio`, `fin`, `duracion_segundos`, `potencia_media_kw`,
`reactiva_media_kvar`, `energia_kwh`). Se agregan `carga_id` (opcional, UUID de `loads.id`)
y `confianza`, que ML debe emitir si quiere que se persistan.

Los campos desconocidos se rechazan (`extra="forbid"`): un `machine_id` o `cos_phi_medio`
que llegue de más tiene que romper la importación, no perderse en silencio.
"""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from src.domain.cargas.ventana_diaria import ventana_dia_argentina

CONTRATO_INTERVALOS_NILM = "nilm.intervalos.v1"
TOLERANCIA_DURACION_S = 1.0


class VentanaNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    desde: AwareDatetime
    hasta: AwareDatetime


class IntervaloNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str = Field(min_length=1, max_length=120)
    carga_id: str | None = Field(default=None, min_length=1, max_length=36)
    inicio: AwareDatetime
    fin: AwareDatetime
    duracion_segundos: float = Field(ge=0)
    potencia_media_kw: float = Field(ge=0)
    reactiva_media_kvar: float | None = None
    energia_kwh: float | None = Field(default=None, ge=0)
    confianza: float | None = Field(default=None, ge=0, le=1)
    origen: Literal["INFERIDA"] = "INFERIDA"

    @model_validator(mode="after")
    def _validar_tiempos(self) -> "IntervaloNilmDTO":
        if self.fin <= self.inicio:
            raise ValueError("fin debe ser posterior a inicio")
        real = (self.fin - self.inicio).total_seconds()
        if abs(real - self.duracion_segundos) > TOLERANCIA_DURACION_S:
            raise ValueError(
                f"duracion_segundos ({self.duracion_segundos}) no coincide con fin - inicio ({real:.1f} s)"
            )
        return self


class ContratoIntervalosNilmDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contrato: Literal["nilm.intervalos.v1"]
    dispositivo_id: str = Field(min_length=1, max_length=36)
    fecha: date
    zona_horaria: Literal["America/Argentina/Buenos_Aires"]
    ventana: VentanaNilmDTO
    intervalos: list[IntervaloNilmDTO] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validar_contrato(self) -> "ContratoIntervalosNilmDTO":
        desde, hasta = ventana_dia_argentina(self.fecha)
        if self.ventana.desde != desde or self.ventana.hasta != hasta:
            raise ValueError(
                f"la ventana no corresponde al día {self.fecha.isoformat()}: "
                f"se esperaba [{desde.isoformat()}, {hasta.isoformat()})"
            )

        vistos: set[tuple] = set()
        for intervalo in self.intervalos:
            if intervalo.inicio < desde or intervalo.fin > hasta:
                raise ValueError(f"intervalo fuera de la ventana del día: {intervalo.inicio.isoformat()}")
            clave = (intervalo.inicio, intervalo.fin)
            if clave in vistos:
                # La tabla receptora es UNIQUE por (dispositivo, inicio, fin): dos cargas no
                # pueden compartir la misma ventana exacta en un medidor.
                raise ValueError(f"ventana repetida en el archivo: {intervalo.inicio.isoformat()}")
            vistos.add(clave)
        return self
