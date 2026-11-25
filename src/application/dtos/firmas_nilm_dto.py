"""src/application/dtos/firmas_nilm_dto.py — Catálogo de firmas confirmadas para `datamaq-ml` (`--firmas`).

Forma fijada por datamaq-ml (su `FirmaConfirmadaDTO` y la sección «Catálogo de firmas» del README).
Lista de objetos con claves exactas. `umbral_marcha_kw` no se exporta: datamaq-ml usa su default
(1.0 kW), y telemetry no tiene ese dato.

`machine_id` es obligatorio en el formato de datamaq-ml. Telemetry lo deriva del `loads.id` de
la carga: es único por medidor, estable en el tiempo, y no sale en el JSON de la salida. Por eso
`load_id` y `machine_id` valen lo mismo en este catálogo.
"""

from pydantic import BaseModel, ConfigDict, Field


class FirmaNilmExportadaDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    machine_id: str = Field(min_length=1, max_length=36)
    nombre: str = Field(min_length=1, max_length=120)
    potencia_nominal_kw: float = Field(gt=0)
    reactiva_tipica_kvar: float
    tolerancia_kw: float = Field(gt=0)
    load_id: str = Field(min_length=1, max_length=36)
