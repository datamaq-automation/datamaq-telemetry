"""tests/fakes/cargas.py — Dobles en memoria compartidos para repositorios de cargas (#388)."""

import dataclasses
from datetime import datetime

from src.domain.cargas.entities import CampanaCaracterizacion, Carga, IntervaloActividadCarga
from src.domain.cargas.ports import (
    RepositorioCampanasPort,
    RepositorioCargasPort,
    RepositorioIntervalosActividadPort,
    RepositorioSeriePotenciaPort,
)
from src.domain.cargas.value_objects import EstadoCampana, MuestraCampana
from src.domain.telemetria.value_objects import LecturaPotenciaTemporal


class FakeCargasRepo(RepositorioCargasPort):
    def __init__(self, *cargas_iniciales: Carga, copiar: bool = False) -> None:
        self._copiar = copiar
        self.cargas: dict[str, Carga] = {c.id: (dataclasses.replace(c) if copiar else c) for c in cargas_iniciales}

    def _ret(self, carga: Carga | None) -> Carga | None:
        if carga is None:
            return None
        return dataclasses.replace(carga) if self._copiar else carga

    def obtener_por_id(self, carga_id: str) -> Carga | None:
        return self._ret(self.cargas.get(carga_id))

    def obtener_por_nombre(self, dispositivo_id: str, nombre: str) -> Carga | None:
        encontrada = next(
            (c for c in self.cargas.values() if c.dispositivo_id == dispositivo_id and c.nombre == nombre),
            None,
        )
        if encontrada is None and self._copiar:
            encontrada = next((c for c in self.cargas.values() if c.nombre == nombre), None)
        return self._ret(encontrada)

    def listar_por_dispositivo(self, dispositivo_id: str, solo_activas: bool = False) -> list[Carga]:
        cargas = [c for c in self.cargas.values() if c.dispositivo_id == dispositivo_id]
        if solo_activas:
            cargas = [c for c in cargas if c.activa]
        cargas = sorted(cargas, key=lambda c: c.nombre)
        return [dataclasses.replace(c) if self._copiar else c for c in cargas]

    def listar(self) -> list[Carga]:
        cargas = sorted(self.cargas.values(), key=lambda c: c.nombre)
        return [dataclasses.replace(c) if self._copiar else c for c in cargas]

    def guardar(self, carga: Carga) -> Carga:
        guardada = dataclasses.replace(carga) if self._copiar else carga
        self.cargas[carga.id] = guardada
        return dataclasses.replace(guardada) if self._copiar else guardada


class FakeCampanasRepo(RepositorioCampanasPort):
    def __init__(self) -> None:
        self.campanas: dict[str, CampanaCaracterizacion] = {}
        self.muestras: dict[str, list[MuestraCampana]] = {}

    def obtener_por_id(self, campana_id: str) -> CampanaCaracterizacion | None:
        return self.campanas.get(campana_id)

    def obtener_en_curso_por_dispositivo(self, dispositivo_id: str) -> CampanaCaracterizacion | None:
        return next(
            (
                c
                for c in self.campanas.values()
                if c.dispositivo_id == dispositivo_id and c.estado == EstadoCampana.EN_CURSO
            ),
            None,
        )

    def listar_en_curso(self) -> list[CampanaCaracterizacion]:
        return [c for c in self.campanas.values() if c.estado == EstadoCampana.EN_CURSO]

    def listar_por_carga(self, carga_id: str) -> list[CampanaCaracterizacion]:
        return [c for c in self.campanas.values() if c.carga_id == carga_id]

    def guardar(self, campana: CampanaCaracterizacion) -> CampanaCaracterizacion:
        self.campanas[campana.id] = campana
        return campana

    def agregar_muestra(self, campana_id: str, muestra: MuestraCampana) -> bool:
        existentes = self.muestras.setdefault(campana_id, [])
        if any(m.momento == muestra.momento for m in existentes):
            return False
        existentes.append(muestra)
        return True

    def listar_muestras(self, campana_id: str) -> list[MuestraCampana]:
        return sorted(self.muestras.get(campana_id, []), key=lambda m: m.momento)


class FakeSeriePotenciaRepo(RepositorioSeriePotenciaPort):
    def __init__(self, lecturas: list[LecturaPotenciaTemporal] | None = None, energia_kwh: float | None = None) -> None:
        self.lecturas = lecturas or []
        self.energia_kwh = energia_kwh

    def listar_serie_potencia(
        self, dispositivo_id: str, desde: datetime, hasta: datetime | None = None, limite: int | None = None
    ) -> list[LecturaPotenciaTemporal]:
        return self.lecturas

    def obtener_energia_consumida_kwh(self, dispositivo_id: str, desde: datetime, hasta: datetime) -> float | None:
        return self.energia_kwh


class FakeIntervalosRepo(RepositorioIntervalosActividadPort):
    def __init__(self) -> None:
        self.intervalos: list[IntervaloActividadCarga] = []
        self._siguiente_id = 1

    def obtener_por_id(self, intervalo_id: int) -> IntervaloActividadCarga | None:
        return next((i for i in self.intervalos if i.id == intervalo_id), None)

    def listar_por_dispositivo(
        self, dispositivo_id: str, desde: datetime, hasta: datetime
    ) -> list[IntervaloActividadCarga]:
        return [i for i in self.intervalos if i.dispositivo_id == dispositivo_id and desde <= i.inicio_at <= hasta]

    def listar_por_carga(self, carga_id: str, limite: int = 100) -> list[IntervaloActividadCarga]:
        return [i for i in self.intervalos if i.carga_id == carga_id][:limite]

    def guardar(self, intervalo: IntervaloActividadCarga) -> IntervaloActividadCarga:
        if intervalo.id is None:
            intervalo.id = self._siguiente_id
            self._siguiente_id += 1
            self.intervalos.append(intervalo)
        return intervalo

    def reemplazar_ventana(
        self,
        dispositivo_id: str,
        desde: datetime,
        hasta: datetime,
        intervalos: list[IntervaloActividadCarga],
        hasta_exclusivo: bool = False,
    ) -> int:
        protegidas = {
            (i.inicio_at, i.fin_at)
            for i in self.intervalos
            if i.dispositivo_id == dispositivo_id and i.es_correccion_humana
        }
        self.intervalos = [
            i
            for i in self.intervalos
            if i.dispositivo_id != dispositivo_id
            or not (desde <= i.inicio_at <= hasta)
            or (i.inicio_at, i.fin_at) in protegidas
        ]
        escritos = 0
        for intervalo in intervalos:
            if (intervalo.inicio_at, intervalo.fin_at) in protegidas:
                continue
            self.guardar(intervalo)
            escritos += 1
        return escritos
