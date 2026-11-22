"""src/application/use_cases/importar_intervalos_nilm.py — Importa el JSON de datamaq-ml a `load_activity_intervals`.

Reemplaza la ventana del día argentino del medidor dentro de una transacción, de modo que
re-importar el mismo archivo deja exactamente la misma tabla (idempotente por `(dispositivo,
inicio, fin)`). Las filas corregidas a mano no se tocan.

Decisión sobre `load_id` nulo: no se inserta. El catálogo de firmas de datamaq-ml no tiene
uuids de `loads` para esas cargas, y crear un `NO_ATRIBUIDO` aquí mezclaría una salida
no identificada con el residual que ya escribe el motor de atribución. Esos intervalos se
cuentan en `omitidos_sin_carga` y se reportan en el log.

Toda carga referida con `load_id` se verifica antes de escribir: si no existe o es de otro
medidor, se rechaza el archivo entero.
"""

from dataclasses import dataclass

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO
from src.domain.cargas.entities import IntervaloActividadCarga
from src.domain.cargas.exceptions import CargaNoEncontradaError
from src.domain.cargas.ports import RepositorioCargasPort, RepositorioIntervalosActividadPort
from src.domain.cargas.value_objects import OrigenClasificacionCarga
from src.domain.cargas.ventana_diaria import ventana_dia_argentina


@dataclass(frozen=True)
class ResultadoImportacionNilm:
    escritos: int
    omitidos_por_correccion_humana: int
    omitidos_sin_carga: int


class ImportarIntervalosNilmUseCase:
    def __init__(self, cargas: RepositorioCargasPort, intervalos: RepositorioIntervalosActividadPort) -> None:
        self.cargas = cargas
        self.intervalos = intervalos

    def ejecutar(self, contrato: ContratoIntervalosNilmDTO) -> ResultadoImportacionNilm:
        dispositivo_id = contrato.medidor.device_id
        desde, hasta = ventana_dia_argentina(contrato.fecha_local)

        # Primero se verifican todas las cargas: una que no existe no debe dejar el día a
        # medio importar.
        for carga_dto in contrato.cargas:
            if carga_dto.load_id is not None:
                self._verificar_carga(dispositivo_id, carga_dto.load_id)

        dominio: list[IntervaloActividadCarga] = []
        omitidos_sin_carga = 0
        for carga_dto in contrato.cargas:
            if carga_dto.load_id is None:
                omitidos_sin_carga += len(carga_dto.intervalos)
                continue
            for item in carga_dto.intervalos:
                dominio.append(
                    IntervaloActividadCarga(
                        id=None,
                        dispositivo_id=dispositivo_id,
                        inicio_at=item.inicio_utc,
                        fin_at=item.fin_utc,
                        carga_id=carga_dto.load_id,
                        potencia_media_w=item.potencia_media_kw * 1000.0,
                        delta_reactiva_var=(
                            item.delta_reactiva_kvar * 1000.0 if item.delta_reactiva_kvar is not None else None
                        ),
                        energia_kwh=item.energia_kwh_medida,
                        confianza=item.confianza,
                        origen=OrigenClasificacionCarga.INFERIDA,
                    )
                )

        escritos = self.intervalos.reemplazar_ventana(dispositivo_id, desde, hasta, dominio, hasta_exclusivo=True)
        return ResultadoImportacionNilm(
            escritos=escritos,
            omitidos_por_correccion_humana=len(dominio) - escritos,
            omitidos_sin_carga=omitidos_sin_carga,
        )

    def _verificar_carga(self, dispositivo_id: str, carga_id: str) -> None:
        carga = self.cargas.obtener_por_id(carga_id)
        if carga is None or carga.dispositivo_id != dispositivo_id:
            raise CargaNoEncontradaError(
                f"La carga '{carga_id}' no existe o no pertenece al dispositivo {dispositivo_id}."
            )
