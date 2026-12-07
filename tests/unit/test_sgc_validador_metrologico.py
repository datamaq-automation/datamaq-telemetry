"""tests/unit/test_sgc_validador_metrologico.py — Tests unitarios para SGC-3 (#335)."""

from datetime import datetime, timezone

from src.domain.sgc.validador_metrologico import ValidadorMetrologicoService
from src.domain.sgc.value_objects import SeveridadNoConformidad
from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.value_objects import (
    Corriente,
    FactorPotencia,
    PotenciaActiva,
    PotenciaReactiva,
    Tension,
)


def _fase(
    *,
    v: float = 220.0,
    i: float = 20.0,
    p: float = 4200.0,
    q: float = 1200.0,
    fp: float = 0.96,
    thd_i: float = 4.0,
) -> MedicionFase:
    return MedicionFase(
        tension=Tension(v),
        corriente=Corriente(i),
        potencia_activa=PotenciaActiva(p),
        potencia_reactiva=PotenciaReactiva(q),
        factor_potencia=FactorPotencia(fp),
        thd_i_porcentaje=thd_i,
    )


def _lectura(
    fase_r: MedicionFase | None = None,
    fase_s: MedicionFase | None = None,
    fase_t: MedicionFase | None = None,
) -> LecturaInstantanea:
    return LecturaInstantanea(
        id=None,
        dispositivo_id="dev-sgc-01",
        registrado_en=datetime(2026, 12, 6, 15, 0, tzinfo=timezone.utc),
        fase_r=fase_r or _fase(),
        fase_s=fase_s or _fase(),
        fase_t=fase_t or _fase(),
    )


class TestValidadorMetrologicoService:
    def test_lectura_normal_es_conforme(self) -> None:
        reporte = ValidadorMetrologicoService.validar_lectura(_lectura())
        assert reporte.conforme is True
        assert reporte.no_conformidades == ()
        assert "CONFORME" in reporte.resumen_tecnico

    def test_detecta_potencia_negativa_sin_solar_como_fase_invertida(self) -> None:
        lectura = _lectura(fase_r=_fase(p=-4100.0, q=-1000.0, fp=-0.95))
        reporte = ValidadorMetrologicoService.validar_lectura(lectura, tiene_generacion_solar=False)

        assert reporte.conforme is False
        codigos = [nc.codigo for nc in reporte.no_conformidades]
        assert "NC-FASE-INVERTIDA-R" in codigos
        nc = next(nc for nc in reporte.no_conformidades if nc.codigo == "NC-FASE-INVERTIDA-R")
        assert nc.severidad == SeveridadNoConformidad.CRITICA
        assert "ct_fases_invertidas" in nc.sugerencia_correctiva

    def test_tolera_potencia_negativa_con_generacion_solar_declarada(self) -> None:
        lectura = _lectura(fase_r=_fase(p=-4100.0, q=-1000.0, fp=-0.95))
        reporte = ValidadorMetrologicoService.validar_lectura(lectura, tiene_generacion_solar=True)
        assert all(nc.codigo != "NC-FASE-INVERTIDA-R" for nc in reporte.no_conformidades)

    def test_detecta_fp_bajo_en_marcha_normal_como_rotacion_incorrecta(self) -> None:
        lectura = _lectura(fase_s=_fase(i=18.0, p=1400.0, q=3800.0, fp=0.35))
        reporte = ValidadorMetrologicoService.validar_lectura(lectura)

        assert reporte.conforme is False
        codigos = [nc.codigo for nc in reporte.no_conformidades]
        assert "NC-FP-DESFASADO-S" in codigos
        nc = next(nc for nc in reporte.no_conformidades if nc.codigo == "NC-FP-DESFASADO-S")
        assert "rotación" in nc.sugerencia_correctiva.lower()

    def test_detecta_thd_i_elevado_en_carga_resistiva_como_saturacion_ti(self) -> None:
        lectura = _lectura(fase_t=_fase(i=25.0, p=5400.0, q=200.0, fp=0.99, thd_i=34.5))
        reporte = ValidadorMetrologicoService.validar_lectura(lectura, carga_resistiva=True)

        assert reporte.conforme is False
        codigos = [nc.codigo for nc in reporte.no_conformidades]
        assert "NC-THD-I-SATURACION-T" in codigos
        nc = next(nc for nc in reporte.no_conformidades if nc.codigo == "NC-THD-I-SATURACION-T")
        assert nc.severidad == SeveridadNoConformidad.MAYOR
        assert "saturación" in nc.sugerencia_correctiva.lower()
        assert reporte.diagnostico_fasorial.dispositivo_id == "dev-sgc-01"
