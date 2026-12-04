#!/usr/bin/env python3
"""scripts/informe_release.py — Informe automático de release con gate de CI (#404, DEV-5).

Genera un informe consolidado (Markdown y/o JSON) de los cambios comprendidos entre
dos referencias git (<desde>..<hasta>), evaluando:
1. Gate de CI: cada commit de la línea principal del rango tiene que venir de un PR cuyo head, con árbol
   idéntico, tenga su último run de ci.yml en verde (mismo criterio que scripts/deploy-local.sh).
2. Migraciones Alembic: revisiones agregadas, exclusividad DDL, contracciones y tablas grandes.
3. Nuevas configuraciones: campos incorporados a Settings (src/infrastructure/settings/config.py).
4. Infraestructura: cambios en systemd, mosquitto y lockfiles de dependencias.
5. Contrato OpenAPI: cambios en specs/openapi.json.

Sale con código 0 si todo está verificado, 1 si hay commits sin CI verde y 2 si no se pudo verificar.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from typing import Any


class ErrorVerificacionCI(RuntimeError):
    """No se pudo consultar el CI: no equivale a que los commits estén verdes."""


def obtener_commits_en_rango(desde: str, hasta: str, solo_primer_padre: bool = False) -> list[dict[str, str]]:
    """Obtiene la lista de commits entre desde y hasta con hash y título."""
    cmd = ["git", "log", f"{desde}..{hasta}", "--pretty=format:%H%x09%s"]
    if solo_primer_padre:
        cmd.append("--first-parent")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Error ejecutando git log {desde}..{hasta}: {res.stderr.strip()}")

    commits = []
    for linea in res.stdout.splitlines():
        linea = linea.strip()
        if not linea:
            continue
        partes = linea.split("\t", 1)
        sha = partes[0]
        mensaje = partes[1] if len(partes) > 1 else ""
        commits.append({"sha": sha, "sha_corto": sha[:7], "mensaje": mensaje})
    return commits


def _gh_api(ruta: str) -> Any:
    """GET a la API de GitHub vía gh, con tres intentos. Nunca devuelve un vacío ante una falla."""
    detalle = ""
    for intento in range(3):
        try:
            res = subprocess.run(["gh", "api", ruta], capture_output=True, text=True, timeout=20)
            if res.returncode == 0:
                return json.loads(res.stdout)
            detalle = res.stderr.strip()
        except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as exc:
            detalle = str(exc)
        if intento < 2:
            time.sleep(2)
    raise ErrorVerificacionCI(f"falló la consulta a GitHub ({ruta}): {detalle}")


def _arbol_de(sha: str) -> str:
    res = subprocess.run(["git", "rev-parse", f"{sha}^{{tree}}"], capture_output=True, text=True)
    if res.returncode != 0:
        raise ErrorVerificacionCI(f"no se pudo leer el árbol de {sha}: {res.stderr.strip()}")
    return res.stdout.strip()


def _estado_ci(sha: str, repo: str) -> str:
    """ci.yml corre solo en pull_request: el run está en el head del PR, no en el commit que quedó en la rama."""
    prs = _gh_api(f"repos/{repo}/commits/{sha}/pulls")
    head = next((pr["head"]["sha"] for pr in prs if pr["merge_commit_sha"] == sha and pr["merged_at"]), None)
    if head is None:
        return "sin_pr"
    if _gh_api(f"repos/{repo}/git/commits/{head}")["tree"]["sha"] != _arbol_de(sha):
        return "arbol_distinto"
    runs = _gh_api(f"repos/{repo}/actions/runs?head_sha={head}&per_page=100")["workflow_runs"]
    # La API devuelve el run más reciente primero.
    for run in runs:
        if run["path"] == ".github/workflows/ci.yml" and run["event"] == "pull_request":
            return run["conclusion"] or "in_progress"
    return "sin_run"


def verificar_ci_commits(
    commits: list[dict[str, str]],
    repo: str = "datamaq-automation/datamaq-telemetry",
) -> tuple[list[str], dict[str, str]]:
    """Devuelve los commits sin CI verde y el estado de cada uno. Si no puede consultar, lanza."""
    if not commits:
        return [], {}
    if not shutil.which("gh"):
        raise ErrorVerificacionCI("gh no está disponible: no se puede verificar el CI.")

    estados = {c["sha"]: _estado_ci(c["sha"], repo) for c in commits}
    return [sha for sha, estado in estados.items() if estado != "success"], estados


def detectar_migraciones(desde: str, hasta: str) -> list[dict[str, Any]]:
    """Detecta archivos de migración Alembic agregados en el rango."""
    cmd = ["git", "diff", "--name-only", "--diff-filter=A", f"{desde}..{hasta}", "--", "alembic/versions/"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return []

    archivos = [linea.strip() for linea in res.stdout.splitlines() if linea.strip().endswith(".py")]
    migraciones = []

    for archivo in archivos:
        contenido = ""
        if os.path.exists(archivo):
            try:
                with open(archivo, encoding="utf-8") as f:
                    contenido = f.read()
            except OSError:
                pass
        else:
            # Leer desde git
            show_cmd = ["git", "show", f"{hasta}:{archivo}"]
            show_res = subprocess.run(show_cmd, capture_output=True, text=True)
            if show_res.returncode == 0:
                contenido = show_res.stdout

        es_contraccion = bool(re.search(r"CONTRACCION\s*=\s*True", contenido))
        requiere_ddl_exclusivo = any(
            p in contenido.upper()
            for p in (
                "PARTITION BY",
                "REMOVE PARTITIONING",
                "DROP TABLE",
                "DROP_TABLE",
                "DROP COLUMN",
                "DROP_COLUMN",
                "TELEMETRY_INSTANTANEOUS",
            )
        )
        toca_tablas_grandes = any(
            t in contenido.lower()
            for t in (
                "telemetria_energy",
                "telemetria_instantaneous",
                "telemetry_energy",
                "telemetry_instantaneous",
            )
        )

        nombre_archivo = os.path.basename(archivo)
        migraciones.append(
            {
                "archivo": archivo,
                "nombre": nombre_archivo,
                "es_contraccion": es_contraccion,
                "requiere_ddl_exclusivo": requiere_ddl_exclusivo,
                "toca_tablas_grandes": toca_tablas_grandes,
            }
        )

    return migraciones


def detectar_cambios_settings(desde: str, hasta: str) -> list[str]:
    """Detecta campos nuevos incorporados en src/infrastructure/settings/config.py."""
    cmd = ["git", "diff", f"{desde}..{hasta}", "--", "src/infrastructure/settings/config.py"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not res.stdout:
        return []

    campos_nuevos = []
    # Buscar líneas agregadas con formato 'nombre_campo: Tipo = ...'
    for linea in res.stdout.splitlines():
        if linea.startswith("+") and not linea.startswith("+++"):
            linea_diff = linea[1:].strip()
            # Detectar definiciones de atributos
            match = re.match(r"^([a-zA-Z_][a-zA-Z0-9_]*)\s*:\s*([^=]+)(?:=.*)?$", linea_diff)
            if match and not linea_diff.startswith("def ") and not linea_diff.startswith("class "):
                nombre = match.group(1)
                if nombre not in ("model_config",):
                    campos_nuevos.append(nombre)

    return list(dict.fromkeys(campos_nuevos))


def detectar_cambios_infraestructura(desde: str, hasta: str) -> list[str]:
    """Detecta archivos de infraestructura modificados (systemd, mosquitto, locks)."""
    patrones = ["deploy/", "requirements*.lock", "requirements*.txt", "Dockerfile"]
    cmd = ["git", "diff", "--name-only", f"{desde}..{hasta}", "--", *patrones]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        return []
    return [linea.strip() for linea in res.stdout.splitlines() if linea.strip()]


def detectar_cambios_openapi(desde: str, hasta: str) -> bool:
    """Verifica si hubo modificaciones en el contrato OpenAPI."""
    cmd = ["git", "diff", "--name-only", f"{desde}..{hasta}", "--", "specs/openapi.json"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    return bool(res.returncode == 0 and res.stdout.strip())


def generar_informe(
    desde: str,
    hasta: str,
    ignorar_ci: bool = False,
    repo: str = "datamaq-automation/datamaq-telemetry",
) -> dict[str, Any]:
    """Construye el informe estructurado del release."""
    commits = obtener_commits_en_rango(desde, hasta)

    sin_ci_verde: list[str] = []
    estados_ci: dict[str, str] = {}
    if not ignorar_ci:
        principales = obtener_commits_en_rango(desde, hasta, solo_primer_padre=True)
        sin_ci_verde, estados_ci = verificar_ci_commits(principales, repo=repo)

    migraciones = detectar_migraciones(desde, hasta)
    nuevos_settings = detectar_cambios_settings(desde, hasta)
    infra = detectar_cambios_infraestructura(desde, hasta)
    cambio_openapi = detectar_cambios_openapi(desde, hasta)

    # Identificar tablas grandes
    ensayo_copia_requerido = any(m["toca_tablas_grandes"] for m in migraciones)

    aprobado = (len(sin_ci_verde) == 0) if not ignorar_ci else True

    return {
        "aprobado": aprobado,
        "ci_verificado": not ignorar_ci,
        "desde": desde,
        "hasta": hasta,
        "total_commits": len(commits),
        "commits": commits,
        "sin_ci_verde": sin_ci_verde,
        "estados_ci": estados_ci,
        "migraciones": migraciones,
        "ensayo_copia_requerido": ensayo_copia_requerido,
        "nuevos_settings": nuevos_settings,
        "infraestructura_modificada": infra,
        "cambio_openapi": cambio_openapi,
    }


def renderizar_markdown(informe: dict[str, Any]) -> str:
    """Renderiza el informe de release en formato Markdown para el PR."""
    estado_gate = "✅ APROBADO" if informe["aprobado"] else "❌ RECHAZADO (commits sin CI verde)"
    if not informe.get("ci_verificado", True):
        estado_gate = "⚠️ NO VERIFICADO (se omitió con --ignorar-ci-rojo)"
    lineas = [
        f"# Informe Automático de Release: `{informe['desde']}..{informe['hasta']}`",
        "",
        f"- **Estado de Gate CI:** {estado_gate}",
        f"- **Total de Commits:** {informe['total_commits']}",
        "",
    ]

    if informe["sin_ci_verde"]:
        lineas.extend(
            [
                "### ⚠️ Commits sin CI Verde Detectados",
                "Los siguientes commits no poseen verificación exitosa registrada en GitHub Actions:",
            ]
        )
        for sha in informe["sin_ci_verde"]:
            lineas.append(f"- `{sha[:7]}` ({informe['estados_ci'].get(sha, 'desconocido')})")
        lineas.append("")

    lineas.append("### 📦 Migraciones de Base de Datos")
    if not informe["migraciones"]:
        lineas.append("Sin nuevas migraciones Alembic.")
    else:
        for m in informe["migraciones"]:
            atributos = []
            if m["es_contraccion"]:
                atributos.append("CONTRACCIÓN")
            if m["requiere_ddl_exclusivo"]:
                atributos.append("DDL EXCLUSIVO")
            if m["toca_tablas_grandes"]:
                atributos.append("TABLA GRANDE (DEV-9 requerido)")
            attr_str = f" [{', '.join(atributos)}]" if atributos else ""
            lineas.append(f"- `{m['nombre']}`{attr_str}")
    lineas.append("")

    lineas.append("### ⚙️ Configuración Nueva (Settings)")
    if not informe["nuevos_settings"]:
        lineas.append("Sin nuevas variables en Settings.")
    else:
        for s in informe["nuevos_settings"]:
            lineas.append(f"- `{s}`")
    lineas.append("")

    lineas.append("### 🛠️ Infraestructura y Dependencias")
    if not informe["infraestructura_modificada"]:
        lineas.append("Sin modificaciones de infraestructura.")
    else:
        for i in informe["infraestructura_modificada"]:
            lineas.append(f"- `{i}`")
    lineas.append("")

    lineas.append("### 📄 Contrato de API (OpenAPI)")
    lineas.append(
        "- Se registraron modificaciones en `specs/openapi.json`."
        if informe["cambio_openapi"]
        else "- Sin cambios en el contrato de API."
    )
    lineas.append("")

    return "\n".join(lineas)


def parse_args(args: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Informe automático de release con gate de CI.")
    parser.add_argument("desde", help="Git ref inicial (ej. origin/main)")
    parser.add_argument("hasta", help="Git ref final (ej. origin/develop)")
    parser.add_argument("--json", action="store_true", help="Salida estándar en JSON")
    parser.add_argument("--json-salida", default=None, help="Ruta para exportar informe JSON")
    parser.add_argument("--md-salida", default=None, help="Ruta para exportar informe Markdown")
    parser.add_argument("--ignorar-ci-rojo", action="store_true", help="Omitir validación estricta de CI")
    parser.add_argument(
        "--repo",
        default="datamaq-automation/datamaq-telemetry",
        help="Repositorio de GitHub (owner/repo)",
    )
    return parser.parse_args(args)


def main() -> int:
    args = parse_args()
    try:
        informe = generar_informe(
            desde=args.desde,
            hasta=args.hasta,
            ignorar_ci=args.ignorar_ci_rojo,
            repo=args.repo,
        )
    except Exception as exc:
        sys.stderr.write(f"ERROR: No se pudo generar el informe de release: {exc}\n")
        return 2

    md = renderizar_markdown(informe)
    salida_json = json.dumps(informe, indent=2)

    if args.json:
        print(salida_json)
    else:
        print(md)

    if args.json_salida:
        try:
            with open(args.json_salida, "w", encoding="utf-8") as f:
                f.write(salida_json + "\n")
        except OSError as e:
            sys.stderr.write(f"ADVERTENCIA: No se pudo escribir {args.json_salida}: {e}\n")

    if args.md_salida:
        try:
            with open(args.md_salida, "w", encoding="utf-8") as f:
                f.write(md + "\n")
        except OSError as e:
            sys.stderr.write(f"ADVERTENCIA: No se pudo escribir {args.md_salida}: {e}\n")

    return 0 if informe["aprobado"] else 1


if __name__ == "__main__":
    sys.exit(main())
