"""tests/fakes/automate.py — Doble en memoria compartido para estados Automate (#388)."""

from datetime import datetime

from src.domain.automate.entities import EstadoEntradaAutomate
from src.domain.automate.ports import RepositorioEstadosEntradaAutomatePort


class FakeEstadosEntradaAutomateRepo(RepositorioEstadosEntradaAutomatePort):
    def __init__(self) -> None:
        self.filas: list[EstadoEntradaAutomate] = []

    def guardar(self, estado: EstadoEntradaAutomate) -> bool:
        if any(
            f.dispositivo_id == estado.dispositivo_id and f.canal == estado.canal and f.t_utc == estado.t_utc
            for f in self.filas
        ):
            return False
        self.filas.append(estado)
        return True

    def ultimo_estado(self, dispositivo_id: str, canal: int) -> EstadoEntradaAutomate | None:
        candidatos = [f for f in self.filas if f.dispositivo_id == dispositivo_id and f.canal == canal]
        return max(candidatos, key=lambda f: f.t_utc) if candidatos else None

    def estado_previo(self, dispositivo_id: str, canal: int, antes_de: datetime) -> EstadoEntradaAutomate | None:
        candidatos = [
            f for f in self.filas if f.dispositivo_id == dispositivo_id and f.canal == canal and f.t_utc < antes_de
        ]
        return max(candidatos, key=lambda f: f.t_utc) if candidatos else None

    def listar_por_ventana(
        self, dispositivo_id: str, canal: int, desde: datetime, hasta: datetime
    ) -> list[EstadoEntradaAutomate]:
        candidatos = [
            f
            for f in self.filas
            if f.dispositivo_id == dispositivo_id and f.canal == canal and desde <= f.t_utc <= hasta
        ]
        return sorted(candidatos, key=lambda f: f.t_utc)
