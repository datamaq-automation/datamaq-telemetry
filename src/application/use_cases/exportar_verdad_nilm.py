"""src/application/use_cases/exportar_verdad_nilm.py — Exportación de verdad de terreno nilm.verdad.v1 (#292, #208).

Reúne los estados del autómata por canal asignado a cargas (contactores), corre la derivación
determinística con política fail-closed, evalúa la calidad del día (OK | DUDOSA | NO_UTILIZABLE)
y construye el contrato VerdadIntervalosDTO.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timezone

from src.application.dtos.verdad_nilm_dto import (
    CONTRATO_VERDAD,
    CalidadVerdadDTO,
    CargaVerdadDTO,
    IntervaloVerdadDTO,
    MedidorVerdadDTO,
    MotivoCalidad,
    VentanaVerdadDTO,
    VerdadIntervalosDTO,
)
from src.domain.automate.derivacion_intervalos import (
    PoliticaDerivacion,
    derivar_intervalos,
    reconstruir_periodos_offline,
)
from src.domain.automate.ports import (
    RepositorioEstadosEntradaAutomatePort,
    RepositorioTransicionesConectividadPort,
)
from src.domain.cargas.entities import Carga
from src.domain.cargas.ports import RepositorioCargasPort
from src.domain.cargas.ventana_diaria import ZONA_HORARIA_NILM, ventana_dia_argentina
from src.domain.telemetria.ports import RepositorioDispositivosPort


@dataclass(frozen=True)
class MetricasExportacionVerdad:
    total_cargas: int
    total_intervalos: int
    estado_calidad: str


class ExportarVerdadNilmUseCase:
    def __init__(
        self,
        repo_dispositivos: RepositorioDispositivosPort,
        repo_cargas: RepositorioCargasPort,
        repo_estados: RepositorioEstadosEntradaAutomatePort,
        repo_conectividad: RepositorioTransicionesConectividadPort | None = None,
        politica: PoliticaDerivacion | None = None,
    ) -> None:
        self.repo_dispositivos = repo_dispositivos
        self.repo_cargas = repo_cargas
        self.repo_estados = repo_estados
        self.repo_conectividad = repo_conectividad
        self.politica = politica or PoliticaDerivacion()

    def _procesar_carga(
        self,
        automate_device_id: str,
        carga: Carga,
        desde: datetime,
        hasta: datetime,
        periodos_offline: Sequence[tuple[datetime, datetime]],
    ) -> tuple[CargaVerdadDTO, dict[str, bool]]:
        canal = carga.canal_entrada
        if canal is None:
            raise ValueError(f"La carga '{carga.id}' no tiene canal de entrada asignado.")
        estado_prev = self.repo_estados.estado_previo(automate_device_id, canal, antes_de=desde)
        estados_ventana = self.repo_estados.listar_por_ventana(automate_device_id, canal, desde=desde, hasta=hasta)

        desvio = any(e.desvio_reloj for e in estados_ventana)
        hora_nc = any(not e.hora_confiable for e in estados_ventana)

        res_deriv = derivar_intervalos(
            estados=estados_ventana,
            desde=desde,
            hasta=hasta,
            politica=self.politica,
            estado_previo=estado_prev,
            periodos_offline=periodos_offline,
        )

        intervalos_carga = [
            IntervaloVerdadDTO(
                inicio_utc=i.inicio_utc,
                fin_utc=i.fin_utc,
                horas=round((i.fin_utc - i.inicio_utc).total_seconds() / 3600.0, 6),
                confianza=1.0 if not i.con_hueco else 0.5,
                origen="MEDIDO",
            )
            for i in res_deriv.intervalos
        ]

        flags = {
            "desvio": desvio,
            "hora_nc": hora_nc,
            "hueco": res_deriv.huecos > 0,
            "abierto": any(i.abierto_al_cierre for i in res_deriv.intervalos),
        }
        return CargaVerdadDTO(load_id=carga.id, nombre=carga.nombre, intervalos=intervalos_carga), flags

    def _evaluar_calidad(self, flags_acum: dict[str, bool], cobertura_pct: float | None) -> CalidadVerdadDTO:
        motivos: list[MotivoCalidad] = []
        if flags_acum["desvio"]:
            motivos.append("desvio_reloj")
        if flags_acum["hora_nc"]:
            motivos.append("hora_no_confiable")
        if flags_acum["hueco"]:
            motivos.append("huecos_seq")
        if flags_acum["abierto"]:
            motivos.append("abierto_al_cierre")

        cob_efectiva = 100.0 if cobertura_pct is None else cobertura_pct
        if cob_efectiva < 90.0:
            motivos.append("sin_cobertura")
            estado = "NO_UTILIZABLE"
        elif motivos:
            estado = "DUDOSA"
        else:
            estado = "OK"

        return CalidadVerdadDTO(estado=estado, motivos=motivos, cobertura_pct=cob_efectiva)

    def ejecutar(
        self,
        automate_device_id: str,
        fecha: date,
        periodos_offline: Sequence[tuple[datetime, datetime]] = (),
        cobertura_pct: float | None = None,
    ) -> tuple[VerdadIntervalosDTO, MetricasExportacionVerdad]:
        dispositivo = self.repo_dispositivos.obtener_por_id(automate_device_id)
        if dispositivo is None:
            raise ValueError(f"No existe el dispositivo {automate_device_id}")

        desde, hasta = ventana_dia_argentina(fecha)

        if not periodos_offline and self.repo_conectividad is not None:
            tr_previa = self.repo_conectividad.transicion_previa(automate_device_id, antes_de=desde)
            trs_ventana = self.repo_conectividad.listar_por_ventana(automate_device_id, desde=desde, hasta=hasta)
            periodos_offline, cob_calc = reconstruir_periodos_offline(trs_ventana, desde, hasta, tr_previa)
            if cobertura_pct is None:
                cobertura_pct = cob_calc

        cargas_totales = self.repo_cargas.listar_por_dispositivo(automate_device_id, solo_activas=False)
        cargas_con_canal = [c for c in cargas_totales if c.canal_entrada is not None]

        cargas_dto: list[CargaVerdadDTO] = []
        flags_acum = {"desvio": False, "hora_nc": False, "hueco": False, "abierto": False}

        for carga in sorted(cargas_con_canal, key=lambda c: c.canal_entrada or 0):
            c_dto, flags = self._procesar_carga(automate_device_id, carga, desde, hasta, periodos_offline)
            cargas_dto.append(c_dto)
            for k, v in flags.items():
                flags_acum[k] = flags_acum[k] or v

        calidad_dto = self._evaluar_calidad(flags_acum, cobertura_pct)
        medidor_dto = MedidorVerdadDTO(
            device_id=dispositivo.id,
            etiqueta_ml=dispositivo.nombre,
            fuente="automata",
            calidad=calidad_dto,
        )

        resultado_dto = VerdadIntervalosDTO(
            contrato=CONTRATO_VERDAD,
            generado_en_utc=datetime.now(timezone.utc),
            fecha_local=fecha,
            zona_horaria=ZONA_HORARIA_NILM,
            ventana_utc=VentanaVerdadDTO(desde=desde, hasta=hasta),
            medidor=medidor_dto,
            cargas=cargas_dto,
        )

        total_intervalos = sum(len(c.intervalos) for c in cargas_dto)
        metricas = MetricasExportacionVerdad(
            total_cargas=len(cargas_dto),
            total_intervalos=total_intervalos,
            estado_calidad=calidad_dto.estado,
        )
        return resultado_dto, metricas
