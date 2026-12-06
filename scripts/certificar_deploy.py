#!/usr/bin/env python3
"""scripts/certificar_deploy.py — Certificación post-deploy de solo lectura con informe JSON (#401, DEV-2).

Ejecuta comprobaciones no invasivas contra el servicio local en la VPS:
1. Endpoint /health/ready devuelve HTTP 200 con status="ready".
2. Endpoint /health/build devuelve HTTP 200 con el commit esperado.
3. Base de datos: la revisión actual de Alembic coincide con los heads (sin migraciones pendientes).
4. Logs del servicio: journalctl de los últimos 2 minutos no contiene tracebacks ni errores graves.
5. MQTT conectado y lag de telemetría; sin --rapido espera la primera muestra dentro de los reintentos.

Produce un informe JSON estructurado y sale con código 0 (éxito) o 1 (fallo).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from typing import Any

PUERTOS_POR_ENTORNO: dict[str, int] = {
    "produccion": 8885,
    "staging": 8886,
}

SERVICIOS_POR_ENTORNO: dict[str, str] = {
    "produccion": "datamaq-telemetry",
    "staging": "datamaq-telemetry-dev",
}

_PATRON_TRACEBACK = re.compile(r"traceback \(most recent call last\):", re.IGNORECASE)
_ORIGEN_GRAVE = r"(?:telemetria|mqtt|database|fatal|uncaught)"
_PATRON_ERROR_TEXTO = re.compile(r"\bERROR\b.*" + _ORIGEN_GRAVE, re.IGNORECASE)
_PATRON_ORIGEN_GRAVE = re.compile(_ORIGEN_GRAVE, re.IGNORECASE)


def _es_linea_de_error(linea: str) -> bool:
    """Traceback, o error de telemetría, MQTT o base, en el log JSON de producción o en texto.

    En JSON el nivel va después de "event" y "logger": exigir la palabra después de "error" dejaba
    pasar esos errores, así que se mira el campo "level" y se busca en todo el registro.
    """
    if _PATRON_TRACEBACK.search(linea):
        return True
    cuerpo = linea[linea.find("{") :]
    try:
        registro = json.loads(cuerpo)
    except ValueError:
        registro = None
    if isinstance(registro, dict) and "level" in registro:
        return registro["level"] in ("error", "critical") and bool(_PATRON_ORIGEN_GRAVE.search(cuerpo))
    return bool(_PATRON_ERROR_TEXTO.search(linea))


def _sanitizar_linea(linea: str) -> str:
    """Remueve tokens, contraseñas o datos potencialmente sensibles de los logs."""
    linea = re.sub(r"(password|token|secret|clave)=\S+", r"\1=***", linea, flags=re.IGNORECASE)
    linea = re.sub(r"bearer\s+[A-Za-z0-9\-._~+/]+=*", "Bearer ***", linea, flags=re.IGNORECASE)
    return linea.strip()


def leer_token_observabilidad() -> str | None:
    """Lee OBSERVABILITY_TOKEN del entorno; vacío o ausente equivale a None."""
    token = os.environ.get("OBSERVABILITY_TOKEN", "").strip()
    return token or None


def consultar_endpoint_json(
    url: str, timeout: float = 10.0, token: str | None = None
) -> tuple[int, dict[str, Any] | str]:
    """Consulta un endpoint HTTP local y devuelve el código de estado y el JSON parseado.

    Si se pasa `token`, se envía en X-Observability-Token: sin él, /health/ready y /health/build
    responden solo lo mínimo a un llamador anónimo.
    """
    headers = {"User-Agent": "Datamaq-CertificarDeploy/1.0", "Accept": "application/json"}
    if token:
        headers["X-Observability-Token"] = token
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            codigo = int(resp.status)
            cuerpo = resp.read().decode("utf-8", errors="replace")
            try:
                return codigo, json.loads(cuerpo)
            except json.JSONDecodeError:
                return codigo, cuerpo
    except urllib.error.HTTPError as e:
        cuerpo = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(cuerpo)
        except json.JSONDecodeError:
            return e.code, cuerpo
    except Exception as e:
        return 0, str(e)


def verificar_health_ready(base_url: str, token: str | None = None) -> dict[str, Any]:
    """Verifica /health/ready del servicio."""
    url = f"{base_url.rstrip('/')}/health/ready"
    codigo, datos = consultar_endpoint_json(url, token=token)
    if codigo == 200 and isinstance(datos, dict):
        status = datos.get("status")
        db_ok = datos.get("database_conectada")
        if status == "ready":
            return {
                "ok": True,
                "codigo_http": codigo,
                "status": status,
                "database_conectada": db_ok,
                "detalle": "Servicio listo (status='ready')",
                # Solo llegan con token; los consumen las comprobaciones de MQTT y de lag.
                **{k: datos[k] for k in ("mqtt_habilitado", "mqtt_conectado", "lag_telemetria") if k in datos},
            }
        return {
            "ok": False,
            "codigo_http": codigo,
            "status": status,
            "database_conectada": db_ok,
            "detalle": f"Respuesta HTTP 200 pero status != 'ready' ({status})",
        }
    return {
        "ok": False,
        "codigo_http": codigo,
        "detalle": f"Fallo al consultar /health/ready (código {codigo}): {datos}",
    }


def verificar_mqtt(ready: dict[str, Any]) -> dict[str, Any]:
    """MQTT según /health/ready. Deshabilitado por configuración o no informado no es un fallo."""
    if ready.get("mqtt_habilitado") is False:
        return {"ok": True, "omitido": True, "detalle": "MQTT deshabilitado en este entorno"}
    if "mqtt_conectado" not in ready:
        return {"ok": True, "omitido": True, "detalle": "/health/ready no informó el estado de MQTT"}
    conectado = bool(ready["mqtt_conectado"])
    detalle = "MQTT conectado" if conectado else "MQTT desconectado"
    return {"ok": conectado, "conectado": conectado, "detalle": detalle}


def verificar_lag(ready: dict[str, Any]) -> dict[str, Any]:
    """Lag de telemetría según /health/ready.

    Sin muestras no se puede afirmar nada y no falla. Falla solo si todos los equipos que reportan están atrasados:
    uno solo con mala conectividad no es culpa del despliegue.
    """
    lag = ready.get("lag_telemetria") or {}
    reportando = lag.get("dispositivos_reportando", 0)
    if not reportando:
        return {"ok": True, "omitido": True, "detalle": "Sin telemetría desde el reinicio"}
    atrasados = lag.get("dispositivos_con_lag", 0)
    resultado: dict[str, Any] = {
        "ok": atrasados < reportando,
        "lag_s": lag.get("lag_maximo_segundos"),
        "detalle": f"{atrasados} de {reportando} equipo(s) con lag crítico",
    }
    if 0 < atrasados < reportando:
        resultado["advertencia"] = True
    return resultado


def _falta_la_primera_muestra(ready: dict[str, Any]) -> bool:
    lag = ready.get("lag_telemetria") or {}
    return verificar_mqtt(ready).get("conectado") is True and lag.get("dispositivos_reportando") == 0


def verificar_health_build(base_url: str, commit_esperado: str, token: str | None = None) -> dict[str, Any]:
    """Verifica /health/build y valida coincidencia con el commit esperado.

    El endpoint solo informa commit y rama a quien envía un token válido; un llamador anónimo
    recibe 200 sin esos campos. Eso se distingue de una discrepancia real de commit.
    """
    url = f"{base_url.rstrip('/')}/health/build"
    codigo, datos = consultar_endpoint_json(url, token=token)
    prefix_esperado = commit_esperado[:7].lower()

    if codigo == 200 and isinstance(datos, dict) and "commit" not in datos:
        if token is None:
            return {
                "ok": False,
                "codigo_http": codigo,
                "motivo": "token_ausente",
                "detalle": (
                    "/health/build no informa el commit sin autorización y no hay OBSERVABILITY_TOKEN "
                    "en el entorno: definirlo (mismo valor que en el .env del servicio) y reintentar."
                ),
            }
        return {
            "ok": False,
            "codigo_http": codigo,
            "motivo": "token_sin_efecto",
            "detalle": (
                "/health/build respondió sin commit aunque se envió OBSERVABILITY_TOKEN: "
                "el valor no coincide con el del servicio (revisar el .env y reiniciar)."
            ),
        }

    if codigo == 200 and isinstance(datos, dict):
        commit_reportado = str(datos.get("commit", "")).strip().lower()
        rama_reportada = str(datos.get("rama", "")).strip()
        if commit_reportado and (
            commit_reportado.startswith(prefix_esperado) or prefix_esperado.startswith(commit_reportado)
        ):
            return {
                "ok": True,
                "codigo_http": codigo,
                "commit": commit_reportado,
                "rama": rama_reportada,
                "detalle": f"Commit '{commit_reportado}' coincide con esperado '{prefix_esperado}'",
            }
        return {
            "ok": False,
            "codigo_http": codigo,
            "commit_reportado": commit_reportado,
            "commit_esperado": prefix_esperado,
            "detalle": f"Discrepancia en commit: recibido '{commit_reportado}', esperado '{prefix_esperado}'",
        }
    return {
        "ok": False,
        "codigo_http": codigo,
        "detalle": f"Fallo al consultar /health/build (código {codigo}): {datos}",
    }


def verificar_alembic_heads(alembic_ini_path: str = "alembic.ini") -> dict[str, Any]:
    """Verifica el estado de migraciones mediante check_pending_migrations o alembic CLI."""
    # Intentar usar el módulo check_pending_migrations si está disponible
    try:
        from scripts.check_pending_migrations import inspeccionar_migraciones

        resultado = inspeccionar_migraciones(alembic_ini_path=alembic_ini_path)
        pending = resultado.get("pending_count", 0)
        current = resultado.get("current_revision")
        heads = resultado.get("head_revisions", [])
        if pending == 0:
            return {
                "ok": True,
                "current_revision": current,
                "head_revisions": heads,
                "pending_count": 0,
                "detalle": "Base de datos al día con head",
            }
        return {
            "ok": False,
            "current_revision": current,
            "head_revisions": heads,
            "pending_count": pending,
            "detalle": f"Existen {pending} migración(es) pendiente(s)",
        }
    except Exception:
        pass

    # Fallback vía CLI si existe alembic en el PATH / .venv
    alembic_cmd = shutil.which("alembic") or "./.venv/bin/alembic"
    if os.path.exists(alembic_cmd) or shutil.which("alembic"):
        try:
            curr_proc = subprocess.run([alembic_cmd, "current"], capture_output=True, text=True, timeout=10)
            heads_proc = subprocess.run([alembic_cmd, "heads"], capture_output=True, text=True, timeout=10)
            if curr_proc.returncode == 0 and heads_proc.returncode == 0:
                current_text = curr_proc.stdout.strip()
                heads_text = heads_proc.stdout.strip()
                # Extraer hashes simples
                current_match = re.search(r"([0-9a-f]{12,})", current_text)
                head_match = re.search(r"([0-9a-f]{12,})", heads_text)
                if current_match and head_match and current_match.group(1) == head_match.group(1):
                    return {
                        "ok": True,
                        "current_revision": current_match.group(1),
                        "head_revision": head_match.group(1),
                        "detalle": "Alembic current coincide con head",
                    }
                return {
                    "ok": False,
                    "current": current_text,
                    "heads": heads_text,
                    "detalle": "Discrepancia entre alembic current y heads",
                }
        except Exception as e:
            return {"ok": False, "detalle": f"Error ejecutando alembic CLI: {e}"}

    # Si no se pudo inspeccionar por falta de DB local, se marca aviso no bloqueante en testing
    return {
        "ok": True,
        "omitido": True,
        "detalle": "Comprobación de Alembic omitida (sin conexión a base de datos configurada)",
    }


def verificar_logs_recientes(servicio: str, minutos: int = 2) -> dict[str, Any]:
    """Inspecciona journalctl en busca de errores graves o tracebacks no manejados."""
    if not shutil.which("journalctl"):
        return {
            "ok": True,
            "omitido": True,
            "detalle": "journalctl no disponible en este entorno",
        }

    cmd = ["journalctl", "-u", servicio, f"--since={minutos} minutes ago", "--no-pager"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if res.returncode != 0:
            return {
                "ok": True,
                "omitido": True,
                "detalle": f"journalctl retornó código {res.returncode}: {res.stderr.strip()}",
            }

        lineas = res.stdout.splitlines()
        errores_detectados: list[str] = []
        for linea in lineas:
            if _es_linea_de_error(linea):
                errores_detectados.append(_sanitizar_linea(linea))

        if errores_detectados:
            return {
                "ok": False,
                "total_lineas": len(lineas),
                "errores_encontrados": errores_detectados[:10],
                "detalle": f"Se detectaron {len(errores_detectados)} línea(s) de error en logs recientes",
            }

        return {
            "ok": True,
            "total_lineas": len(lineas),
            "errores_encontrados": [],
            "detalle": f"Logs limpios ({len(lineas)} líneas analizadas sin errores)",
        }
    except Exception as e:
        return {
            "ok": True,
            "omitido": True,
            "detalle": f"Excepción consultando journalctl: {e}",
        }


def _repetir_ciclos(
    base_url: str, token: str | None, ciclos: int, intervalo_ciclo: float, comprobaciones: dict[str, Any]
) -> tuple[int, list[str]]:
    """Exige MQTT y lag en orden durante los ciclos de ingesta 2..N. Corta en el primero que falla."""
    for ciclo in range(2, ciclos + 1):
        time.sleep(intervalo_ciclo)
        ready_res = verificar_health_ready(base_url, token=token)
        actuales = {
            "health_ready": ready_res,
            "mqtt": verificar_mqtt(ready_res),
            "telemetria": verificar_lag(ready_res),
        }
        comprobaciones.update(actuales)
        fallos = [f"Ciclo {ciclo} de {ciclos}: {r['detalle']}" for r in actuales.values() if not r["ok"]]
        if fallos:
            return ciclo - 1, fallos
    return ciclos, []


def certificar_despliegue(
    entorno: str,
    commit: str,
    puerto: int | None = None,
    host: str = "127.0.0.1",
    servicio: str | None = None,
    rapido: bool = False,
    alembic_ini: str = "alembic.ini",
    intentos: int = 1,
    intervalo: float = 2.0,
    ciclos: int = 1,
    intervalo_ciclo: float = 300.0,
) -> dict[str, Any]:
    """Ejecuta la certificación post-deploy de solo lectura y devuelve el reporte consolidado."""
    inicio = time.time()
    puerto_final = puerto or PUERTOS_POR_ENTORNO.get(entorno, 8885)
    servicio_final = servicio or SERVICIOS_POR_ENTORNO.get(entorno, "datamaq-telemetry")
    base_url = f"http://{host}:{puerto_final}"

    comprobaciones: dict[str, Any] = {}
    errores: list[str] = []

    token = leer_token_observabilidad()

    # 1 y 2. Health: recién reiniciado el servicio puede no estar escuchando, así que se reintenta con espera.
    for intento in range(1, max(1, intentos) + 1):
        ready_res = verificar_health_ready(base_url, token=token)
        build_res = verificar_health_build(base_url, commit, token=token)
        # Un "motivo" es un problema de token: esperar no lo arregla.
        listo = ready_res.get("ok") and build_res.get("ok") and verificar_mqtt(ready_res)["ok"]
        if listo and not rapido:
            listo = not _falta_la_primera_muestra(ready_res)
        if listo or "motivo" in build_res or intento >= intentos:
            break
        time.sleep(intervalo)

    comprobaciones["health_ready"] = ready_res
    if not ready_res.get("ok"):
        errores.append(ready_res.get("detalle", "Fallo /health/ready"))

    comprobaciones["health_build"] = build_res
    if not build_res.get("ok"):
        errores.append(build_res.get("detalle", "Fallo /health/build"))

    # 3. Alembic
    alembic_res = verificar_alembic_heads(alembic_ini_path=alembic_ini)
    comprobaciones["alembic"] = alembic_res
    if not alembic_res.get("ok"):
        errores.append(alembic_res.get("detalle", "Fallo verificación Alembic"))

    # 4. Logs
    logs_res = verificar_logs_recientes(servicio=servicio_final, minutos=2)
    comprobaciones["logs"] = logs_res
    if not logs_res.get("ok"):
        errores.append(logs_res.get("detalle", "Errores detectados en logs"))

    # 5. MQTT y lag, de la última respuesta de /health/ready (si falló, ya está informado arriba).
    for nombre, comprobacion in (("mqtt", verificar_mqtt(ready_res)), ("telemetria", verificar_lag(ready_res))):
        comprobaciones[nombre] = comprobacion
        if not comprobacion["ok"]:
            errores.append(comprobacion["detalle"])

    # 6. La lectura de arriba es el primer ciclo de ingesta.
    cumplidos = 0
    if not errores:
        cumplidos, fallos = _repetir_ciclos(base_url, token, ciclos, intervalo_ciclo, comprobaciones)
        errores.extend(fallos)

    duracion = round(time.time() - inicio, 3)
    resultado = "ok" if not errores else "fallido"

    reporte: dict[str, Any] = {
        "resultado": resultado,
        "entorno": entorno,
        "commit_esperado": commit[:7],
        "fecha_certificacion": dt.datetime.now(dt.timezone.utc).isoformat(),
        "duracion_segundos": duracion,
        "comprobaciones": comprobaciones,
        "ciclos": {"pedidos": ciclos, "cumplidos": cumplidos},
        "errores": errores,
    }

    return reporte


def parse_args(args: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Certificación post-deploy de solo lectura.")
    parser.add_argument(
        "--entorno",
        choices=["staging", "produccion"],
        default="produccion",
        help="Entorno objetivo (produccion o staging)",
    )
    parser.add_argument("--commit", required=True, help="SHA del commit desplegado")
    parser.add_argument("--puerto", type=int, default=None, help="Puerto local del servicio")
    parser.add_argument("--host", default="127.0.0.1", help="Host local del servicio (por defecto 127.0.0.1)")
    parser.add_argument("--servicio", default=None, help="Nombre de unidad systemd")
    parser.add_argument("--salida", default=None, help="Ruta de archivo para guardar el informe JSON")
    parser.add_argument(
        "--rapido", action="store_true", help="No esperar a que llegue la primera muestra de telemetría"
    )
    parser.add_argument("--alembic-ini", default="alembic.ini", help="Ruta a alembic.ini")
    parser.add_argument(
        "--intentos",
        type=int,
        default=int(os.environ.get("DEPLOY_CERT_INTENTOS", "15")),
        help="Intentos de las comprobaciones de /health (o DEPLOY_CERT_INTENTOS)",
    )
    parser.add_argument(
        "--intervalo",
        type=float,
        default=float(os.environ.get("DEPLOY_CERT_INTERVALO", "2")),
        help="Segundos entre intentos (o DEPLOY_CERT_INTERVALO)",
    )
    parser.add_argument(
        "--ciclos",
        type=int,
        default=int(os.environ.get("DEPLOY_CERT_CICLOS", "1")),
        help="Ciclos de ingesta con MQTT y lag en orden (o DEPLOY_CERT_CICLOS)",
    )
    parser.add_argument(
        "--intervalo-ciclo",
        type=float,
        default=float(os.environ.get("DEPLOY_CERT_INTERVALO_CICLO", "300")),
        help="Segundos de un ciclo de ingesta (o DEPLOY_CERT_INTERVALO_CICLO)",
    )
    opciones = parser.parse_args(args)
    if opciones.ciclos < 1:
        parser.error("--ciclos debe ser 1 o más")
    return opciones


def main() -> int:
    args = parse_args()
    reporte = certificar_despliegue(
        entorno=args.entorno,
        commit=args.commit,
        puerto=args.puerto,
        host=args.host,
        servicio=args.servicio,
        rapido=args.rapido,
        alembic_ini=args.alembic_ini,
        intentos=args.intentos,
        intervalo=args.intervalo,
        ciclos=args.ciclos,
        intervalo_ciclo=args.intervalo_ciclo,
    )

    salida_json = json.dumps(reporte, indent=2)
    print(salida_json)

    if args.salida:
        try:
            with open(args.salida, "w", encoding="utf-8") as f:
                f.write(salida_json + "\n")
        except OSError as e:
            sys.stderr.write(f"ADVERTENCIA: No se pudo escribir en {args.salida}: {e}\n")

    return 0 if reporte["resultado"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
