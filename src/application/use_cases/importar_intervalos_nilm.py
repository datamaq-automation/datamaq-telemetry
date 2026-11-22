"""src/application/use_cases/importar_intervalos_nilm.py — Importa el JSON de datamaq-ml a `load_activity_intervals`.

Reemplaza la ventana del día argentino dentro de una transacción, de modo que re-importar
el mismo archivo deja exactamente la misma tabla (idempotente por `(dispositivo, inicio,
fin)`). Las filas corregidas a mano no se tocan.

Toda carga referida se resuelve antes de escribir nada: si una falta o pertenece a otro
medidor, se rechaza el archivo entero.
"""

from dataclasses import dataclass

from src.application.dtos.intervalos_nilm_dto import ContratoIntervalosNilmDTO, IntervaloNilmDTO
from src.domain.cargas.entities import IntervaloActividadCarga
from src.domain.cargas.exceptions import CargaNoEncontradaError
from src.domain.cargas.ports import RepositorioCargasPort, RepositorioIntervalosActividadPort
from src.domain.cargas.value_objects import OrigenClasificacionCarga
from src.domain.cargas.ventana_diaria import ventana_dia_argentina


@dataclass(frozen=True)
class ResultadoImportacionNilm:
    escritos: int
    omitidos_por_correccion_humana: int


class ImportarIntervalosNilmUseCase:
    def __init__(self, cargas: RepositorioCargasPort, intervalos: RepositorioIntervalosActividadPort) -> None:
        self.cargas = cargas
        self.intervalos = intervalos

    def ejecutar(self, contrato: ContratoIntervalosNilmDTO) -> ResultadoImportacionNilm:
        dispositivo_id = contrato.dispositivo_id
        desde, hasta = ventana_dia_argentina(contrato.fecha)

        # Primero se resuelven todas las cargas: un nombre que no existe no debe dejar
        # el día a medio importar.
        dominio = [self._a_dominio(dispositivo_id, item) for item in contrato.intervalos]

        escritos = self.intervalos.reemplazar_ventana(dispositivo_id, desde, hasta, dominio, hasta_exclusivo=True)
        return ResultadoImportacionNilm(
            escritos=escritos,
            omitidos_por_correccion_humana=len(dominio) - escritos,
        )

    def _a_dominio(self, dispositivo_id: str, item: IntervaloNilmDTO) -> IntervaloActividadCarga:
        carga_id = self._resolver_carga(dispositivo_id, item)
        return IntervaloActividadCarga(
            id=None,
            dispositivo_id=dispositivo_id,
            inicio_at=item.inicio,
            fin_at=item.fin,
            carga_id=carga_id,
            potencia_media_w=item.potencia_media_kw * 1000.0,
            delta_reactiva_var=item.reactiva_media_kvar * 1000.0 if item.reactiva_media_kvar is not None else None,
            energia_kwh=item.energia_kwh,
            confianza=item.confianza,
            origen=OrigenClasificacionCarga.INFERIDA,
        )

    def _resolver_carga(self, dispositivo_id: str, item: IntervaloNilmDTO) -> str:
        if item.carga_id is not None:
            carga = self.cargas.obtener_por_id(item.carga_id)
            if carga is None or carga.dispositivo_id != dispositivo_id:
                raise CargaNoEncontradaError(
                    f"La carga '{item.carga_id}' no existe o no pertenece al dispositivo {dispositivo_id}."
                )
            return carga.id

        carga = self.cargas.obtener_por_nombre(dispositivo_id, item.nombre)
        if carga is None:
            raise CargaNoEncontradaError(
                f"No hay una carga llamada '{item.nombre}' en el dispositivo {dispositivo_id}."
            )
        return carga.id
