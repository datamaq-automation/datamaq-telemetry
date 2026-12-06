"""src/application/use_cases/ingestar_nilm_disponibilidad.py — Ingesta idempotente de nilm.intervalos.v1 en machine_availability_events (datamaq#208)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime

from pydantic import BaseModel, Field

from src.application.dtos.intervalos_nilm_dto import CargaNilmDTO, ContratoIntervalosNilmDTO
from src.domain.disponibilidad.entities import EventoDisponibilidad
from src.domain.disponibilidad.ports import RepositorioEventosDisponibilidadPort, RepositorioMaquinasPort
from src.domain.disponibilidad.value_objects import EstadoMaquina, OrigenClasificacion


class ResumenMaquinaNilmDTO(BaseModel):
    """Resumen de ingesta diaria por máquina."""

    maquina_id: str
    eventos_eliminados: int = Field(ge=0)
    eventos_insertados: int = Field(ge=0)
    intervalos_omitidos_duplicados: int = Field(ge=0)
    intervalos_omitidos_correccion_humana: int = Field(ge=0)
    energia_total_kwh: float = Field(ge=0.0)
    horas_marcha_totales: float = Field(ge=0.0)


class ResultadoIngestaNilmDisponibilidadDTO(BaseModel):
    """Resultado consolidado de la ingesta idempotente NILM en machine_availability_events."""

    contrato: str
    fecha_local: date
    dispositivo_id: str
    maquinas_actualizadas: int = Field(ge=0)
    eventos_eliminados: int = Field(ge=0)
    eventos_insertados: int = Field(ge=0)
    cargas_sin_maquina: int = Field(ge=0)
    intervalos_omitidos_duplicados: int = Field(ge=0)
    intervalos_omitidos_correccion_humana: int = Field(ge=0)
    resumen_por_maquina: list[ResumenMaquinaNilmDTO] = Field(default_factory=list)


@dataclass
class _AcumuladorMaquina:
    eventos: list[EventoDisponibilidad] = field(default_factory=list)
    claves: set[tuple[datetime, datetime]] = field(default_factory=set)
    duplicados: int = 0
    energia_kwh: float = 0.0
    horas: float = 0.0


class IngestarNilmDisponibilidadUseCase:
    """Ingesta idempotente de intervalos `nilm.intervalos.v1` en `machine_availability_events`."""

    def __init__(
        self,
        repo_maquinas: RepositorioMaquinasPort,
        repo_eventos: RepositorioEventosDisponibilidadPort,
    ) -> None:
        self._repo_maquinas = repo_maquinas
        self._repo_eventos = repo_eventos

    def _acumular_carga(
        self,
        contrato_nombre: str,
        carga: CargaNilmDTO,
        maquina_id: str,
        acum: _AcumuladorMaquina,
    ) -> None:
        for intervalo in carga.intervalos:
            clave = (intervalo.inicio_utc, intervalo.fin_utc)
            if clave in acum.claves:
                acum.duplicados += 1
                continue
            acum.claves.add(clave)
            acum.energia_kwh += intervalo.energia_kwh_medida
            acum.horas += intervalo.horas
            metadatos = {
                "contrato": contrato_nombre,
                "load_id": carga.load_id,
                "carga_nombre": carga.nombre,
                "energia_kwh_medida": round(intervalo.energia_kwh_medida, 4),
                "delta_reactiva_kvar": intervalo.delta_reactiva_kvar,
                "confianza": round(intervalo.confianza, 4),
            }
            acum.eventos.append(
                EventoDisponibilidad(
                    id=None,
                    maquina_id=maquina_id,
                    estado=EstadoMaquina.MARCHA,
                    inicio_at=intervalo.inicio_utc,
                    fin_at=intervalo.fin_utc,
                    potencia_promedio_w=round(intervalo.potencia_media_kw * 1000.0, 2),
                    origen=OrigenClasificacion.NILM,
                    comentario=json.dumps(metadatos, ensure_ascii=False, sort_keys=True),
                )
            )

    def ejecutar(self, contrato: ContratoIntervalosNilmDTO) -> ResultadoIngestaNilmDisponibilidadDTO:
        desde = contrato.ventana_utc.desde
        hasta = contrato.ventana_utc.hasta
        maquina_dispositivo = self._repo_maquinas.obtener_por_dispositivo_id(contrato.medidor.device_id)

        acumuladores: dict[str, _AcumuladorMaquina] = {}
        cargas_sin_maquina = 0

        if not contrato.cargas and maquina_dispositivo is not None:
            acumuladores[maquina_dispositivo.id] = _AcumuladorMaquina()

        for carga in contrato.cargas:
            maquina = (
                self._repo_maquinas.obtener_por_id(carga.load_id) if carga.load_id else None
            ) or maquina_dispositivo
            if maquina is None:
                cargas_sin_maquina += 1
                continue
            acum = acumuladores.setdefault(maquina.id, _AcumuladorMaquina())
            self._acumular_carga(contrato.contrato, carga, maquina.id, acum)

        resumen: list[ResumenMaquinaNilmDTO] = []
        total_eliminados = total_insertados = total_duplicados = total_omitidos_humanos = 0

        for m_id, acum in acumuladores.items():
            eliminados, insertados, omitidos_humanos = self._repo_eventos.reemplazar_ventana_nilm(
                maquina_id=m_id,
                desde=desde,
                hasta=hasta,
                eventos=acum.eventos,
            )
            total_eliminados += eliminados
            total_insertados += insertados
            total_duplicados += acum.duplicados
            total_omitidos_humanos += omitidos_humanos
            resumen.append(
                ResumenMaquinaNilmDTO(
                    maquina_id=m_id,
                    eventos_eliminados=eliminados,
                    eventos_insertados=insertados,
                    intervalos_omitidos_duplicados=acum.duplicados,
                    intervalos_omitidos_correccion_humana=omitidos_humanos,
                    energia_total_kwh=round(acum.energia_kwh, 4),
                    horas_marcha_totales=round(acum.horas, 4),
                )
            )

        return ResultadoIngestaNilmDisponibilidadDTO(
            contrato=contrato.contrato,
            fecha_local=contrato.fecha_local,
            dispositivo_id=contrato.medidor.device_id,
            maquinas_actualizadas=len(resumen),
            eventos_eliminados=total_eliminados,
            eventos_insertados=total_insertados,
            cargas_sin_maquina=cargas_sin_maquina,
            intervalos_omitidos_duplicados=total_duplicados,
            intervalos_omitidos_correccion_humana=total_omitidos_humanos,
            resumen_por_maquina=resumen,
        )
