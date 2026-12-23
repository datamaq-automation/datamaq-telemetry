"""tests/fakes/telemetria.py — Dobles en memoria compartidos para repositorios de telemetría y dispositivos (#388)."""

from dataclasses import replace
from datetime import datetime, timezone
from typing import ClassVar

from src.domain.telemetria.entities import (
    AcumuladoEnergia,
    AlertaDispositivo,
    Dispositivo,
    LecturaInstantanea,
    LogEstadoDispositivo,
)
from src.domain.telemetria.ports import RepositorioDispositivosPort, RepositorioTelemetriaPort
from src.domain.telemetria.ports_avisos import RepositorioAvisosCortePort
from src.domain.telemetria.ports_cqrs import RepositorioPurgaTelemetriaPort
from src.domain.telemetria.value_objects import EstadoAvisoCorte, LecturaPotenciaTemporal, MacAddress


class FakeDispositivosRepo(RepositorioDispositivosPort):
    def __init__(self) -> None:
        self.dispositivos: dict[str, Dispositivo] = {}

    def obtener_por_id(self, dispositivo_id: str) -> Dispositivo | None:
        return self.dispositivos.get(dispositivo_id)

    def obtener_por_uid(self, uid: MacAddress, medidor_id: int = 0) -> Dispositivo | None:
        for d in self.dispositivos.values():
            if d.device_uid.valor == uid.valor and d.medidor_id == medidor_id:
                return d
        return None

    def listar(self, planta_id: str | None = None, organizacion_id: str | None = None) -> list[Dispositivo]:
        if planta_id:
            return [d for d in self.dispositivos.values() if d.planta_id == planta_id]
        return list(self.dispositivos.values())

    def contar_por_organizacion(self, organizacion_id: str) -> int:
        return len([d for d in self.dispositivos.values() if d.planta_id])

    def guardar(self, dispositivo: Dispositivo) -> Dispositivo:
        existente = self.dispositivos.get(dispositivo.id)
        if existente and existente.visto_por_ultima_vez and dispositivo.visto_por_ultima_vez:
            t1 = (
                existente.visto_por_ultima_vez
                if existente.visto_por_ultima_vez.tzinfo
                else existente.visto_por_ultima_vez.replace(tzinfo=timezone.utc)
            )
            t2 = (
                dispositivo.visto_por_ultima_vez
                if dispositivo.visto_por_ultima_vez.tzinfo
                else dispositivo.visto_por_ultima_vez.replace(tzinfo=timezone.utc)
            )
            if t1 > t2:
                dispositivo.visto_por_ultima_vez = existente.visto_por_ultima_vez
        self.dispositivos[dispositivo.id] = dispositivo
        return dispositivo

    def actualizar_heartbeat(
        self,
        dispositivo_id: str,
        estado: object,
        visto_por_ultima_vez: datetime | None,
        numero_serie: str | None = None,
        version_fw: str | None = None,
        version_hw: str | None = None,
    ) -> None:
        d = self.dispositivos.get(dispositivo_id)
        if not d:
            return
        d.estado = estado  # type: ignore[assignment]
        if d.visto_por_ultima_vez is None:
            d.visto_por_ultima_vez = visto_por_ultima_vez
        elif visto_por_ultima_vez is not None:
            t1 = (
                d.visto_por_ultima_vez
                if d.visto_por_ultima_vez.tzinfo
                else d.visto_por_ultima_vez.replace(tzinfo=timezone.utc)
            )
            t2 = (
                visto_por_ultima_vez
                if visto_por_ultima_vez.tzinfo
                else visto_por_ultima_vez.replace(tzinfo=timezone.utc)
            )
            if t2 > t1:
                d.visto_por_ultima_vez = visto_por_ultima_vez
        if numero_serie:
            d.numero_serie = numero_serie
        if version_fw:
            d.version_fw = version_fw
        if version_hw:
            d.version_hw = version_hw


class FakeTelemetriaRepo(RepositorioTelemetriaPort, RepositorioPurgaTelemetriaPort):
    def __init__(self) -> None:
        self.instantaneas: list[LecturaInstantanea] = []
        self.energias: list[AcumuladoEnergia] = []
        self.logs: list[LogEstadoDispositivo] = []
        self.alertas: list[AlertaDispositivo] = []

    def guardar_instantanea(self, lectura: LecturaInstantanea) -> None:
        self.instantaneas.append(lectura)

    def guardar_energia(self, acumulado: AcumuladoEnergia, prioritario: bool = True) -> None:
        self.energias.append(acumulado)

    def guardar_log_estado(self, log: LogEstadoDispositivo) -> None:
        self.logs.append(log)

    def guardar_alerta(self, alerta: AlertaDispositivo) -> None:
        if alerta.id is not None:
            for idx, existing in enumerate(self.alertas):
                if existing.id == alerta.id:
                    self.alertas[idx] = alerta
                    return
        else:
            alerta.id = len(self.alertas) + 1
        self.alertas.append(alerta)

    def listar_alertas(
        self,
        dispositivo_id: str | None = None,
        solo_abiertas: bool = False,
        severidad: str | None = None,
        limite: int = 100,
        desde: datetime | None = None,
        hasta: datetime | None = None,
        organizacion_id: str | None = None,
    ) -> list[AlertaDispositivo]:
        q = list(self.alertas)
        if dispositivo_id:
            q = [a for a in q if a.dispositivo_id == dispositivo_id]
        if solo_abiertas:
            q = [a for a in q if not a.esta_resuelta]
        if severidad:
            q = [a for a in q if a.severidad.value == severidad.upper()]
        if desde:
            q = [a for a in q if a.disparada_en >= desde]
        if hasta:
            q = [a for a in q if a.disparada_en <= hasta]
        return q[:limite]

    def obtener_alerta_por_id(self, alerta_id: int) -> AlertaDispositivo | None:
        for a in self.alertas:
            if a.id == alerta_id:
                return a
        return None

    def obtener_ultima_instantanea(self, dispositivo_id: str) -> LecturaInstantanea | None:
        for inst in reversed(self.instantaneas):
            if inst.dispositivo_id == dispositivo_id:
                return inst
        return None

    def obtener_ultimo_acumulado(self, dispositivo_id: str) -> AcumuladoEnergia | None:
        for acc in reversed(self.energias):
            if acc.dispositivo_id == dispositivo_id:
                return acc
        return None

    @staticmethod
    def _gte(a: datetime, b: datetime) -> bool:
        a_utc = a if a.tzinfo is not None else a.replace(tzinfo=timezone.utc)
        b_utc = b if b.tzinfo is not None else b.replace(tzinfo=timezone.utc)
        return a_utc >= b_utc

    def listar_instantaneas(
        self, dispositivo_id: str, limite: int, desde: datetime | None = None, hasta: datetime | None = None
    ) -> list[LecturaInstantanea]:
        q = [i for i in self.instantaneas if i.dispositivo_id == dispositivo_id]
        if desde:
            q = [i for i in q if self._gte(i.registrado_en, desde)]
        if hasta:
            q = [i for i in q if self._gte(hasta, i.registrado_en)]
        return q[:limite]

    def listar_energias(
        self, dispositivo_id: str, limite: int, desde: datetime | None = None
    ) -> list[AcumuladoEnergia]:
        q = [e for e in self.energias if e.dispositivo_id == dispositivo_id]
        if desde:
            q = [e for e in q if self._gte(e.registrado_en, desde)]
        return q[:limite]

    def listar_ultimos_acumulados_por_periodo(
        self, dispositivo_id: str, desde: datetime | None = None, granularidad: str = "day", zona: str = "UTC"
    ) -> list[AcumuladoEnergia]:
        q = [e for e in self.energias if e.dispositivo_id == dispositivo_id]
        if desde:
            q = [e for e in q if self._gte(e.registrado_en, desde)]
        return q

    def listar_potencias_para_histograma(
        self, dispositivo_id: str, desde: datetime, limite: int | None = None
    ) -> list[LecturaPotenciaTemporal]:
        items = [
            LecturaPotenciaTemporal(momento=i.registrado_en, potencia_w=i.potencia_activa_total.vatios)
            for i in self.instantaneas
            if i.dispositivo_id == dispositivo_id
            and i.potencia_activa_total is not None
            and self._gte(i.registrado_en, desde)
        ]
        items.sort(key=lambda x: x.momento)
        if limite is not None:
            items = items[:limite]
        return items

    def purgar_instantaneas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        prev = len(self.instantaneas)
        self.instantaneas = [i for i in self.instantaneas if self._gte(i.registrado_en, fecha_limite)]
        return prev - len(self.instantaneas)

    def purgar_energias_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        prev = len(self.energias)
        self.energias = [e for e in self.energias if self._gte(e.registrado_en, fecha_limite)]
        return prev - len(self.energias)

    def purgar_status_logs_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        prev = len(self.logs)
        self.logs = [log_item for log_item in self.logs if self._gte(log_item.registrado_en, fecha_limite)]
        return prev - len(self.logs)

    def purgar_alertas_resueltas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        prev = len(self.alertas)
        self.alertas = [
            a for a in self.alertas if not (a.esta_resuelta and a.resuelta_en and a.resuelta_en < fecha_limite)
        ]
        return prev - len(self.alertas)

    def guardar_anomalia(self, device_id: str, error_s: float, recorded_at: datetime) -> None:
        pass

    def obtener_error_promedio(self, device_id: str, desde: datetime, hasta: datetime) -> float | None:
        return None

    def obtener_potencia_bucketizada(
        self, device_ids: list[str], desde: datetime, hasta: datetime, bucket_segundos: int = 300
    ) -> list[float]:
        return []

    obtener_potencia_bucketizada_sql = obtener_potencia_bucketizada


class SpyPurgaTelemetriaRepo(FakeTelemetriaRepo):
    """Cuenta lo que la simulación contaría y registra cualquier borrado."""

    CONTEOS: ClassVar[dict[str, int]] = {"inst": 7, "energia": 3, "logs": 2, "alertas": 1}

    def __init__(self) -> None:
        super().__init__()
        self.borrados: list[str] = []

    def contar_instantaneas_anteriores_a(self, fecha_limite: datetime) -> int:
        return self.CONTEOS["inst"]

    def contar_energias_anteriores_a(self, fecha_limite: datetime) -> int:
        return self.CONTEOS["energia"]

    def contar_status_logs_anteriores_a(self, fecha_limite: datetime) -> int:
        return self.CONTEOS["logs"]

    def contar_alertas_resueltas_anteriores_a(self, fecha_limite: datetime) -> int:
        return self.CONTEOS["alertas"]

    def purgar_instantaneas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        self.borrados.append("inst")
        return 0

    def purgar_energias_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        self.borrados.append("energia")
        return 0

    def purgar_status_logs_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        self.borrados.append("logs")
        return 0

    def purgar_alertas_resueltas_anteriores_a(self, fecha_limite: datetime, batch_size: int = 1000) -> int:
        self.borrados.append("alertas")
        return 0


class FakeAvisosCorteRepo(RepositorioAvisosCortePort):
    """Lee las mismas alertas que `FakeTelemetriaRepo` y devuelve copias, como hace el repositorio de MySQL."""

    def __init__(self, repo_telemetria: FakeTelemetriaRepo) -> None:
        self._repo = repo_telemetria

    def listar_pendientes(self, limite: int = 50) -> list[AlertaDispositivo]:
        de_vuelta = (EstadoAvisoCorte.VUELTA_PENDIENTE, EstadoAvisoCorte.CORTE_Y_VUELTA_PENDIENTE)
        pendientes = [
            replace(a)
            for a in self._repo.alertas
            if a.aviso_correo in de_vuelta
            or (a.aviso_correo is EstadoAvisoCorte.CORTE_PENDIENTE and not a.esta_resuelta)
        ]
        return sorted(pendientes, key=lambda a: a.disparada_en)[:limite]

    def cambiar_estado(self, alerta_id: int, desde: EstadoAvisoCorte, hasta: EstadoAvisoCorte) -> bool:
        alerta = self._repo.obtener_alerta_por_id(alerta_id)
        if alerta is None or alerta.aviso_correo is not desde:
            return False
        alerta.aviso_correo = hasta
        return True
