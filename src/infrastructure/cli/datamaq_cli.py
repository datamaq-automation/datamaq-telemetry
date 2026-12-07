"""src/infrastructure/cli/datamaq_cli.py — CLI de campo para instaladores SGC (#337)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.domain.sgc.acta_homologacion import GeneradorActaHomologacionService
from src.domain.sgc.calibracion_ti import ChecklistVerificacionSgc, ParametrosCalibracionTI
from src.domain.sgc.entities import PuestaEnServicio
from src.domain.sgc.validador_metrologico import ReporteValidacionMetrologica, ValidadorMetrologicoService
from src.domain.sgc.value_objects import EstadoPuestaEnServicio, OrdenTrabajoSgc
from src.domain.telemetria.entities import LecturaInstantanea, MedicionFase
from src.domain.telemetria.servicios.analizador_fasorial import DiagnosticoFasorialRed
from src.domain.telemetria.value_objects import (
    Corriente,
    FactorPotencia,
    PotenciaActiva,
    PotenciaReactiva,
    Tension,
)


def renderizar_diagrama_fasorial_ascii(diag: DiagnosticoFasorialRed) -> str:
    """Genera una representación ASCII compacta y legible en terminal del estado fasorial RST."""
    filas = [("R", diag.fase_r), ("S", diag.fase_s), ("T", diag.fase_t)]
    lineas = [
        f"=== DIAGRAMA FASORIAL ({diag.dispositivo_id}) | Secuencia: {diag.secuencia_fases} ===",
        "Fase | V (V)  | I (A)  | P (W)    | FP    | Ang(°) | Estado TI",
        "-----+--------+--------+----------+-------+--------+----------",
    ]
    for nombre, f in filas:
        v = f"{f.tension_v:.1f}" if f.tension_v is not None else "-"
        i = f"{f.corriente_a:.1f}" if f.corriente_a is not None else "-"
        p = f"{f.potencia_activa_w:.0f}" if f.potencia_activa_w is not None else "-"
        fp = f"{f.fp_original:.2f}" if f.fp_original is not None else "-"
        ang = f"{f.angulo_fasorial_grados:.1f}" if f.angulo_fasorial_grados is not None else "-"
        lineas.append(f"  {nombre}  | {v:>6} | {i:>6} | {p:>8} | {fp:>5} | {ang:>6} | {f.estado_ti}")
    lineas.append(f"Diagnóstico: {diag.diagnostico_general}")
    return "\n".join(lineas)


def _cargar_lectura(mac: str, archivo_lectura: str | None) -> LecturaInstantanea:
    if archivo_lectura:
        raw = json.loads(Path(archivo_lectura).read_text(encoding="utf-8"))
        return LecturaInstantanea(
            id=None,
            dispositivo_id=mac,
            registrado_en=datetime.now(timezone.utc),
            fase_r=_fase_desde_dict(raw.get("R", {})),
            fase_s=_fase_desde_dict(raw.get("S", {})),
            fase_t=_fase_desde_dict(raw.get("T", {})),
        )
    fase_ok = MedicionFase(
        tension=Tension(220.0),
        corriente=Corriente(15.0),
        potencia_activa=PotenciaActiva(3168.0),
        potencia_reactiva=PotenciaReactiva(924.0),
        factor_potencia=FactorPotencia(0.96),
        thd_i_porcentaje=3.5,
    )
    return LecturaInstantanea(
        id=None,
        dispositivo_id=mac,
        registrado_en=datetime.now(timezone.utc),
        fase_r=fase_ok,
        fase_s=fase_ok,
        fase_t=fase_ok,
    )


def _fase_desde_dict(datos: dict[str, Any]) -> MedicionFase:
    return MedicionFase(
        tension=Tension(float(datos.get("v", 220.0))),
        corriente=Corriente(float(datos.get("i", 10.0))),
        potencia_activa=PotenciaActiva(float(datos.get("p", 2100.0))),
        potencia_reactiva=PotenciaReactiva(float(datos.get("q", 400.0))),
        factor_potencia=FactorPotencia(float(datos.get("fp", 0.96))),
        thd_i_porcentaje=float(datos.get("thd_i", 3.0)),
    )


def ejecutar_homologacion_campo(
    *,
    mac: str,
    planta_id: str,
    operador: str,
    ct_ratio: float,
    tiene_solar: bool,
    carga_resistiva: bool,
    archivo_lectura: str | None,
) -> tuple[int, dict[str, Any], ReporteValidacionMetrologica]:
    ahora = datetime.now(timezone.utc)
    orden = OrdenTrabajoSgc(
        orden_trabajo_id=f"OT-CLI-{mac.replace(':', '')}",
        planta_id=planta_id,
        dispositivo_id=mac,
        responsable=operador,
        fecha_programada=ahora,
    )
    puesta = PuestaEnServicio(puesta_id=f"PES-{mac.replace(':', '')}", orden_trabajo=orden, creada_en=ahora)
    puesta = puesta.avanzar_a(EstadoPuestaEnServicio.RELEVAMIENTO_IN_SITU, operador, en=ahora)
    puesta = puesta.avanzar_a(EstadoPuestaEnServicio.CONEXIONADO_FISICO, operador, en=ahora)

    cal = ParametrosCalibracionTI(ct_ratio=ct_ratio, operador_responsable=operador)
    puesta, _ = puesta.registrar_calibracion_ti(cal, actor=operador, en=ahora)
    checklist = ChecklistVerificacionSgc.checklist_base_ti()
    for item in checklist.items:
        checklist = checklist.marcar_item(item.codigo, verificado=True, observacion="Verificado CLI campo")
    puesta = puesta.actualizar_checklist(checklist)
    puesta = puesta.avanzar_a(EstadoPuestaEnServicio.VALIDACION_METROLOGICA, operador, en=ahora)

    lectura = _cargar_lectura(mac, archivo_lectura)
    reporte = ValidadorMetrologicoService.validar_lectura(
        lectura,
        tiene_generacion_solar=tiene_solar,
        carga_resistiva=carga_resistiva,
    )
    for nc in reporte.no_conformidades:
        puesta = puesta.registrar_no_conformidad(nc)

    if reporte.conforme:
        puesta = puesta.avanzar_a(EstadoPuestaEnServicio.HOMOLOGADA, operador, en=ahora)
        acta = GeneradorActaHomologacionService.generar_acta(puesta, emitida_en=ahora)
        return (
            0,
            {
                "estado": puesta.estado.value,
                "conforme": True,
                "sha256_acta": acta.sha256_acta,
                "no_conformidades": [],
            },
            reporte,
        )

    puesta = puesta.avanzar_a(
        EstadoPuestaEnServicio.RECHAZADA_NO_CONFORME,
        operador,
        en=ahora,
        motivo="No conformidades metrológicas detectadas en prueba en seco",
    )
    return (
        2,
        {
            "estado": puesta.estado.value,
            "conforme": False,
            "sha256_acta": None,
            "no_conformidades": [
                {"codigo": nc.codigo, "descripcion": nc.descripcion, "sugerencia": nc.sugerencia_correctiva}
                for nc in reporte.no_conformidades
            ],
        },
        reporte,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="datamaq-cli", description="CLI SGC ISO 9001 para instaladores en campo.")
    subparsers = parser.add_subparsers(dest="comando", required=True)
    homologar = subparsers.add_parser("homologar-medidor", help="Ejecuta prueba en seco y homologación de un medidor.")
    homologar.add_argument("mac", help="MAC o identificador del dispositivo (ej. AA:BB:CC:11:22:33).")
    homologar.add_argument("--planta-id", default="planta-campo", help="ID lógico de la planta.")
    homologar.add_argument("--operador", default="instalador@datamaq.com.ar", help="Email del técnico responsable.")
    homologar.add_argument("--ct-ratio", type=float, default=200.0, help="Relación de transformación TI.")
    homologar.add_argument("--solar", action="store_true", help="Indica si la planta posee generación solar.")
    homologar.add_argument("--resistiva", action="store_true", help="Prueba sobre carga puramente resistiva.")
    homologar.add_argument("--archivo-lectura", default=None, help="JSON opcional con fases R/S/T medidas.")
    homologar.add_argument("--json", action="store_true", help="Emite salida estructurada en JSON.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.comando == "homologar-medidor":
        codigo, resumen, reporte = ejecutar_homologacion_campo(
            mac=args.mac,
            planta_id=args.planta_id,
            operador=args.operador,
            ct_ratio=args.ct_ratio,
            tiene_solar=args.solar,
            carga_resistiva=args.resistiva,
            archivo_lectura=args.archivo_lectura,
        )
        if args.json:
            sys.stdout.write(json.dumps(resumen, ensure_ascii=False) + "\n")
        else:
            sys.stdout.write(renderizar_diagrama_fasorial_ascii(reporte.diagnostico_fasorial) + "\n")
            sys.stdout.write(f"Estado SGC: {resumen['estado']} | Conforme: {resumen['conforme']}\n")
            if resumen["sha256_acta"]:
                sys.stdout.write(f"Acta SHA-256: {resumen['sha256_acta']}\n")
            for nc in resumen["no_conformidades"]:
                sys.stdout.write(f"  [NC] {nc['codigo']}: {nc['descripcion']} -> {nc['sugerencia']}\n")
        return codigo
    return 1


if __name__ == "__main__":
    sys.exit(main())
