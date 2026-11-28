"""scripts/gauntlet_reporter.py — Generador y validador del resumen estructurado del Gauntlet (#381 / CON-1).

Produce y valida reports/gauntlet-resumen.json según el contrato transversal de calidad.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any


def obtener_commit_actual() -> str:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout.strip()
    except Exception:
        pass
    return "unknown"


def extraer_tests_desde_junit(ruta_xml: Path) -> tuple[dict[str, int], list[dict[str, Any]], list[dict[str, Any]]]:
    resumen = {"total": 0, "pasados": 0, "fallidos": 0, "salteados": 0, "xfailed": 0}
    fallidos = []
    salteados = []

    if not ruta_xml.exists():
        return resumen, fallidos, salteados

    try:
        tree = ET.parse(ruta_xml)
        root = tree.getroot()

        for testsuite in root.iter("testsuite"):
            resumen["total"] += int(testsuite.attrib.get("tests", 0))
            resumen["fallidos"] += int(testsuite.attrib.get("failures", 0)) + int(testsuite.attrib.get("errors", 0))
            resumen["salteados"] += int(testsuite.attrib.get("skipped", 0))

        for testcase in root.iter("testcase"):
            classname = testcase.attrib.get("classname", "")
            name = testcase.attrib.get("name", "")
            archivo = testcase.attrib.get("file", classname.replace(".", "/") + ".py")
            linea_str = testcase.attrib.get("line", "1")
            linea = int(linea_str) if linea_str.isdigit() else 1
            nodeid = f"{archivo}::{name}" if archivo else name

            failure = testcase.find("failure")
            error = testcase.find("error")
            elem_fallo = failure if failure is not None else error

            if elem_fallo is not None:
                mensaje = elem_fallo.attrib.get("message", "") or (elem_fallo.text or "").strip()[:200]
                fallidos.append(
                    {
                        "nodeid": nodeid,
                        "archivo": archivo,
                        "linea": linea,
                        "mensaje": mensaje,
                    }
                )

            skipped = testcase.find("skipped")
            if skipped is not None:
                motivo = skipped.attrib.get("message", "") or (skipped.text or "").strip()[:200]
                salteados.append(
                    {
                        "nodeid": nodeid,
                        "archivo": archivo,
                        "linea": linea,
                        "motivo": motivo,
                    }
                )

        resumen["pasados"] = max(0, resumen["total"] - resumen["fallidos"] - resumen["salteados"] - resumen["xfailed"])
    except Exception as exc:
        sys.stderr.write(f"Error parseando JUnit XML {ruta_xml}: {exc}\n")

    return resumen, fallidos, salteados


def extraer_cobertura_desde_txt(ruta_txt: Path) -> dict[str, Any]:
    cobertura = {
        "porcentaje": 0.0,
        "minimo_requerido": 90.0,
        "lineas_totales": 0,
        "lineas_faltantes": 0,
    }

    if not ruta_txt.exists():
        return cobertura

    try:
        contenido = ruta_txt.read_text(encoding="utf-8", errors="replace")

        # Buscar Required test coverage of X% reached
        m_req = re.search(r"Required test coverage of\s*([\d.]+)%", contenido)
        if m_req:
            cobertura["minimo_requerido"] = float(m_req.group(1))

        # Buscar TOTAL con ramas: TOTAL  23076   1668   5274    669    91%
        m_total_branch = re.search(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)%", contenido, re.MULTILINE)
        if m_total_branch:
            cobertura["lineas_totales"] = int(m_total_branch.group(1))
            cobertura["lineas_faltantes"] = int(m_total_branch.group(2))
            cobertura["ramas_totales"] = int(m_total_branch.group(3))
            cobertura["ramas_faltantes"] = int(m_total_branch.group(4))
            tot_elem = cobertura["lineas_totales"] + cobertura["ramas_totales"]
            if tot_elem > 0:
                cub = (cobertura["lineas_totales"] - cobertura["lineas_faltantes"]) + (
                    cobertura["ramas_totales"] - cobertura["ramas_faltantes"]
                )
                cobertura["porcentaje"] = round((cub / tot_elem) * 100.0, 2)
            else:
                cobertura["porcentaje"] = float(m_total_branch.group(5))
        else:
            # Buscar TOTAL simple: TOTAL 23075 1668 93%
            m_total = re.search(r"^TOTAL\s+(\d+)\s+(\d+)\s+(\d+)%", contenido, re.MULTILINE)
            if m_total:
                cobertura["lineas_totales"] = int(m_total.group(1))
                cobertura["lineas_faltantes"] = int(m_total.group(2))
                cobertura["porcentaje"] = float(m_total.group(3))

        # Buscar Total coverage: 92.77% si está explícito
        m_pct = re.search(r"Total coverage:\s*([\d.]+)%", contenido)
        if m_pct:
            cobertura["porcentaje"] = float(m_pct.group(1))

        # Cobertura de src/domain
        stmts_d, miss_d, b_d, bp_d = 0, 0, 0, 0
        for linea in contenido.splitlines():
            linea_str = linea.strip()
            if linea_str.startswith("src/domain/"):
                partes = re.split(r"\s+", linea_str)
                if len(partes) >= 6:
                    try:
                        stmts_d += int(partes[1])
                        miss_d += int(partes[2])
                        b_d += int(partes[3])
                        bp_d += int(partes[4])
                    except ValueError:
                        continue
        if (stmts_d + b_d) > 0:
            cobertura["dominio_porcentaje"] = round(((stmts_d - miss_d + b_d - bp_d) / (stmts_d + b_d)) * 100.0, 2)
    except Exception as exc:
        sys.stderr.write(f"Error parseando cobertura {ruta_txt}: {exc}\n")

    return cobertura


def construir_resumen(
    repo: str,
    commit: str,
    inicio: str,
    fin: str,
    duracion_total_s: float,
    estado: str,
    codigo_salida: int,
    modo: str,
    etapas: list[dict[str, Any]],
    tests: dict[str, int],
    cobertura: dict[str, Any],
    fallidos: list[dict[str, Any]],
    avisos: list[str],
    skips: list[dict[str, Any]] | None = None,
    load_inicial: str | None = None,
) -> dict[str, Any]:
    resultado = {
        "repo": repo,
        "commit": commit,
        "inicio": inicio,
        "fin": fin,
        "duracion_total_s": round(duracion_total_s, 2),
        "estado": estado,
        "codigo_salida": codigo_salida,
        "modo": modo,
        "etapas": etapas,
        "tests": tests,
        "cobertura": cobertura,
        "fallidos": fallidos,
        "skips": skips or [],
        "avisos": avisos,
    }
    if load_inicial:
        resultado["load_inicial"] = load_inicial
    return resultado


def validar_contra_esquema(datos: dict[str, Any], ruta_esquema: Path) -> tuple[bool, str]:
    try:
        import jsonschema

        if not ruta_esquema.exists():
            return False, f"Esquema no encontrado en {ruta_esquema}"

        with open(ruta_esquema, encoding="utf-8") as f:
            esquema = json.load(f)

        jsonschema.validate(instance=datos, schema=esquema)
        return True, "Válido"
    except ImportError:
        # Validación básica manual si jsonschema no está instalado
        campos = [
            "repo",
            "commit",
            "inicio",
            "fin",
            "duracion_total_s",
            "estado",
            "codigo_salida",
            "modo",
            "etapas",
            "tests",
            "cobertura",
            "fallidos",
            "avisos",
        ]
        faltantes = [c for c in campos if c not in datos]
        if faltantes:
            return False, f"Faltan campos requeridos: {faltantes}"
        return True, "Válido (básico sin jsonschema)"
    except Exception as exc:
        return False, str(exc)


def main() -> None:
    parser = argparse.ArgumentParser(description="Gestor de reportes del Gauntlet")
    subparsers = parser.add_subparsers(dest="comando", required=True)

    # Subcomando: generar
    p_generar = subparsers.add_parser("generar")
    p_generar.add_argument("--inicio", required=True)
    p_generar.add_argument("--fin", required=True)
    p_generar.add_argument("--duracion", type=float, required=True)
    p_generar.add_argument("--estado", choices=["pass", "fail"], required=True)
    p_generar.add_argument("--codigo-salida", type=int, required=True)
    p_generar.add_argument("--modo", choices=["fast", "full"], required=True)
    p_generar.add_argument("--etapas-json", required=True, help="Ruta o string JSON con lista de etapas")
    p_generar.add_argument(
        "--load-inicial", default=None, help="Carga promedio del sistema al inicio del gauntlet (#380)"
    )
    p_generar.add_argument("--junit-xml", default="reports/junit-unit.xml")
    p_generar.add_argument("--cov-txt", default=".coverage_report.txt")
    p_generar.add_argument("--salida", default="reports/gauntlet-resumen.json")

    args = parser.parse_args()

    if args.comando == "generar":
        # Parsear etapas
        if os.path.exists(args.etapas_json):
            with open(args.etapas_json, encoding="utf-8") as f:
                etapas = json.load(f)
        else:
            etapas = json.loads(args.etapas_json)

        junit_path = Path(args.junit_xml)
        cov_path = Path(args.cov_txt)

        tests, fallidos, salteados = extraer_tests_desde_junit(junit_path)
        cobertura = extraer_cobertura_desde_txt(cov_path)

        commit = obtener_commit_actual()

        resumen = construir_resumen(
            repo="datamaq-telemetry",
            commit=commit,
            inicio=args.inicio,
            fin=args.fin,
            duracion_total_s=args.duracion,
            estado=args.estado,
            codigo_salida=args.codigo_salida,
            modo=args.modo,
            etapas=etapas,
            tests=tests,
            cobertura=cobertura,
            fallidos=fallidos,
            avisos=[],
            skips=salteados,
            load_inicial=args.load_inicial,
        )

        out_path = Path(args.salida)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(resumen, f, indent=2, ensure_ascii=False)

        schema_path = Path(__file__).resolve().parent.parent / "specs" / "schemas" / "gauntlet_resumen.schema.json"
        es_valido, motivo = validar_contra_esquema(resumen, schema_path)
        if not es_valido:
            sys.stderr.write(f"ADVERTENCIA: el reporte generado no valida contra el esquema: {motivo}\n")


if __name__ == "__main__":
    main()
