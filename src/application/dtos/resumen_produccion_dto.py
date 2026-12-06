"""src/application/dtos/resumen_produccion_dto.py — Contrato del resumen de producción de una máquina (#547).

En `unidades`, null y 0 no son lo mismo: null es "no se sabe". Los campos sin dato van en null, no se omiten.
"""

from enum import Enum

from pydantic import BaseModel

from src.application.dtos.tipos import FechaHoraUTC


class EstadoResumenProduccion(str, Enum):
    OK = "OK"
    SIN_DATOS = "SIN_DATOS"  # hay Automate vinculado y todavía no llegó ninguna lectura del contador
    SIN_EQUIPO = "SIN_EQUIPO"  # la máquina no tiene un Automate vinculado en su planta


class TotalProduccionDTO(BaseModel):
    unidades: float | None  # último valor del contador, no el histórico de la línea
    leido_en: FechaHoraUTC | None


class ProduccionHoyDTO(BaseModel):
    unidades: float | None
    desde: FechaHoraUTC  # medianoche local de la planta
    hasta: FechaHoraUTC
    base_en: FechaHoraUTC | None  # lectura desde la que se cuenta; muy anterior a `desde` indica un corte
    lecturas: int  # las recibidas entre `desde` y `hasta`; la base solo si cae adentro
    reinicios: int
    retrocesos: int


class ResumenProduccionResponseDTO(BaseModel):
    maquina_id: str
    estado: EstadoResumenProduccion
    unidad: str | None
    zona_horaria: str
    total: TotalProduccionDTO
    hoy: ProduccionHoyDTO
    ultima_lectura_en: FechaHoraUTC | None
    hora_confiable: bool | None  # de la última lectura
