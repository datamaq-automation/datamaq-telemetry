"""src/application/use_cases/exportar_firmas_confirmadas.py — Catálogo `--firmas` de datamaq-ml, desde telemetry.

Solo lectura. Toma las cargas activas del medidor cuya firma tiene origen `CONFIRMADA` y las
convierte al formato de datamaq-ml. La conversión:

- `machine_id` y `load_id`: el `loads.id` de la carga (ver `dtos/firmas_nilm_dto.py`).
- `potencia_nominal_kw`: potencia de la firma (`potencia_w`) en kW. Es la que se empareja con el
  agregado; la potencia de placa (`nameplate_power_w`) no es la de régimen y no se usa.
- `reactiva_tipica_kvar`: reactiva de la firma en kvar; 0.0 si no está medida.
- `tolerancia_kw`: la dispersión medida de la firma en kW. Si no hay dispersión (0), se usa el
  default de datamaq-ml (5.0 kW) y la carga queda en `sin_tolerancia_medida` para avisar.

Si ninguna carga tiene firma confirmada, falla con `SinFirmasConfirmadasError`.
"""

from dataclasses import dataclass

from src.application.dtos.firmas_nilm_dto import FirmaNilmExportadaDTO
from src.domain.cargas.exceptions import SinFirmasConfirmadasError
from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.cargas.value_objects import OrigenFirma

TOLERANCIA_DEFAULT_KW = 5.0  # default de datamaq-ml (`FirmaConfirmadaDTO.tolerancia_kw`)


@dataclass(frozen=True)
class ResultadoExportacionFirmas:
    firmas: tuple[FirmaNilmExportadaDTO, ...]
    sin_tolerancia_medida: tuple[str, ...]


class ExportarFirmasConfirmadasUseCase:
    def __init__(self, cargas: RepositorioCargasPort) -> None:
        self.cargas = cargas

    def ejecutar(self, dispositivo_id: str) -> ResultadoExportacionFirmas:
        firmas: list[FirmaNilmExportadaDTO] = []
        sin_tolerancia: list[str] = []

        for carga in self.cargas.listar_por_dispositivo(dispositivo_id, solo_activas=True):
            firma = carga.firma
            if firma is None or firma.origen != OrigenFirma.CONFIRMADA:
                continue

            if firma.dispersion_w > 0:
                tolerancia_kw = firma.dispersion_w / 1000.0
            else:
                tolerancia_kw = TOLERANCIA_DEFAULT_KW
                sin_tolerancia.append(carga.id)

            firmas.append(
                FirmaNilmExportadaDTO(
                    machine_id=carga.id,
                    nombre=carga.nombre,
                    potencia_nominal_kw=firma.potencia_w / 1000.0,
                    reactiva_tipica_kvar=(firma.potencia_reactiva_var or 0.0) / 1000.0,
                    tolerancia_kw=tolerancia_kw,
                    load_id=carga.id,
                )
            )

        if not firmas:
            raise SinFirmasConfirmadasError(
                f"El dispositivo {dispositivo_id} no tiene cargas activas con firma CONFIRMADA: "
                "no hay catálogo que exportar."
            )
        return ResultadoExportacionFirmas(firmas=tuple(firmas), sin_tolerancia_medida=tuple(sin_tolerancia))
