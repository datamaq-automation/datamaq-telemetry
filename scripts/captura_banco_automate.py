"""scripts/captura_banco_automate.py — Captura lo que publica un Automate 24V-4M (#539).

Dos modos, que guardan cada mensaje tal como llega en un archivo JSON por líneas:

- mesa (por defecto): levanta un broker Mosquitto descartable en esta máquina y se conecta solo a 127.0.0.1;
- `--remoto HOST`: se suscribe, SOLO LECTURA y con TLS, a un broker donde el equipo ya publica.

El script nunca publica. No usa `.env` ni la base. Instrucciones: docs/captura_banco_automate.md.
"""

import argparse
import getpass
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

USUARIO = "banco"
# El 1883 suele estar ocupado por el Mosquitto del sistema.
PUERTO_POR_DEFECTO = 1884
TOPICO_POR_DEFECTO = "auto24v4m/#"
BINARIO_MOSQUITTO = "/usr/sbin/mosquitto"
PUERTO_TLS = 8883
VARIABLE_USUARIO = "CAPTURA_MQTT_USUARIO"
VARIABLE_CLAVE = "CAPTURA_MQTT_CLAVE"


def registro_de_mensaje(topico: str, cuerpo: bytes, retenido: bool, recibido_en: datetime) -> dict[str, Any]:
    """Un mensaje sin interpretar: texto si es UTF-8; si no (datalogger), los bytes en hexadecimal."""
    registro: dict[str, Any] = {
        "recibido_en": recibido_en.isoformat(timespec="milliseconds"),
        "topico": topico,
        "retenido": retenido,
        "bytes": len(cuerpo),
    }
    try:
        registro["texto"] = cuerpo.decode("utf-8")
    except UnicodeDecodeError:
        registro["hex"] = cuerpo.hex()
    return registro


def configuracion_broker(puerto: int, ip_escucha: str, archivo_claves: Path) -> str:
    return f"listener {puerto} {ip_escucha}\nallow_anonymous false\npassword_file {archivo_claves}\n"


def _iniciar_broker(carpeta: Path, puerto: int, ip_escucha: str, clave: str, log: Path) -> subprocess.Popen[bytes]:
    binario = shutil.which("mosquitto") or BINARIO_MOSQUITTO
    claves = carpeta / "claves"
    subprocess.run(["mosquitto_passwd", "-b", "-c", str(claves), USUARIO, clave], check=True)
    configuracion = carpeta / "mosquitto.conf"
    configuracion.write_text(configuracion_broker(puerto, ip_escucha, claves), encoding="utf-8")
    with log.open("wb") as salida_log:
        proceso = subprocess.Popen([binario, "-c", str(configuracion), "-v"], stdout=salida_log, stderr=salida_log)
    time.sleep(1.0)
    if proceso.poll() is not None:
        raise SystemExit(f"[!] El broker no arrancó (¿puerto {puerto} ocupado?). Ver {log}")
    return proceso


def _crear_suscriptor(usuario: str, clave: str, topico: str, archivo: Path) -> mqtt.Client:
    """Cliente que solo se suscribe. El identificador es al azar para no desconectar al equipo."""
    rechazado = threading.Event()

    def al_conectar(cliente, _datos, _flags, motivo, _propiedades=None) -> None:
        if motivo != 0:
            print(f"[!] El broker rechazó la conexión: {motivo}", file=sys.stderr)
            # Sin reintentos: insistir con credenciales rechazadas puede terminar en un bloqueo.
            rechazado.set()
            cliente.disconnect()
            return
        print(f"[=] Capturando '{topico}'")
        cliente.subscribe(topico, qos=1)

    def al_suscribir(_cliente, _datos, _mid, motivos, _propiedades=None) -> None:
        if any(motivo.is_failure for motivo in motivos):
            print(f"[!] El broker no permite suscribirse a '{topico}'", file=sys.stderr)

    def al_recibir(_cliente, _datos, mensaje) -> None:
        registro = registro_de_mensaje(mensaje.topic, mensaje.payload, bool(mensaje.retain), datetime.now(timezone.utc))
        with archivo.open("a", encoding="utf-8") as salida:
            salida.write(json.dumps(registro, ensure_ascii=False) + "\n")
        vista = registro.get("texto", f"<binario {registro['bytes']} bytes>")
        print(f"{registro['recibido_en'][11:23]}Z {mensaje.topic} {vista[:120]}", flush=True)

    cliente = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=f"captura-{secrets.token_hex(4)}", userdata=rechazado)
    cliente.username_pw_set(usuario, clave)
    cliente.on_connect = al_conectar
    cliente.on_subscribe = al_suscribir
    cliente.on_message = al_recibir
    return cliente


def _escuchar(cliente: mqtt.Client, host: str, puerto: int, duracion_s: float | None) -> None:
    try:
        cliente.connect(host, puerto)
    except OSError as error:  # incluye los errores de TLS
        raise SystemExit(f"[!] No se pudo conectar a {host}:{puerto}: {error}") from error
    cliente.loop_start()
    try:
        _esperar(duracion_s, cliente.user_data_get())
    finally:
        cliente.disconnect()
        cliente.loop_stop()


def _preparar_archivo(salida: str | None) -> Path:
    archivo = Path(salida or f"reports/captura_automate_{datetime.now():%Y%m%d_%H%M%S}.jsonl").resolve()
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.touch(mode=0o600)
    return archivo


def capturar(argumentos: argparse.Namespace) -> Path:
    """Modo mesa: broker descartable local."""
    puerto = argumentos.puerto or PUERTO_POR_DEFECTO
    archivo = _preparar_archivo(argumentos.salida)
    clave = argumentos.clave or secrets.token_hex(6)
    log = archivo.with_suffix(".broker.log")
    with tempfile.TemporaryDirectory(prefix="banco-automate-") as carpeta:
        broker = _iniciar_broker(Path(carpeta), puerto, argumentos.ip_escucha, clave, log)
        try:
            print(f"Configurar en el Automate: broker = IP de esta máquina, puerto {puerto}, sin TLS")
            print(f"  usuario: {USUARIO}   clave: {clave}")
            print(f"Archivo: {archivo}\nCortar con Ctrl+C.")
            cliente = _crear_suscriptor(USUARIO, clave, argumentos.topico, archivo)
            _escuchar(cliente, "127.0.0.1", puerto, argumentos.duracion)
        finally:
            broker.terminate()
            broker.wait(timeout=10)
    return archivo


def validar_topico_remoto(topico: str) -> None:
    """En un broker compartido solo se escucha el equipo propio: sin comodines en el prefijo ni en el id."""
    niveles = topico.split("/")
    if len(niveles) < 3 or any(not nivel or "#" in nivel or "+" in nivel for nivel in niveles[:2]):
        raise SystemExit(
            "[!] En modo remoto el tópico debe nombrar el equipo, por ejemplo auto24v4m/AABBCCDDEEFF/#. "
            "Un comodín más amplio podría capturar datos de terceros."
        )


def credenciales_remotas() -> tuple[str, str]:
    """De variables de entorno o preguntadas por terminal. No se guardan ni se imprimen."""
    usuario = os.environ.get(VARIABLE_USUARIO) or input("Usuario MQTT: ").strip()
    clave = os.environ.get(VARIABLE_CLAVE) or getpass.getpass("Clave MQTT: ")
    if not usuario or not clave:
        raise SystemExit("[!] Faltan usuario o clave del broker remoto.")
    return usuario, clave


def capturar_remoto(argumentos: argparse.Namespace) -> Path:
    """Suscripción de solo lectura con TLS y certificado verificado."""
    if argumentos.clave:
        raise SystemExit(f"[!] --clave es solo para la mesa. En remoto usar {VARIABLE_CLAVE} o el prompt.")
    validar_topico_remoto(argumentos.topico)
    usuario, clave = credenciales_remotas()
    archivo = _preparar_archivo(argumentos.salida)
    cliente = _crear_suscriptor(usuario, clave, argumentos.topico, archivo)
    cliente.tls_set(ca_certs=argumentos.ca)  # sin CA propia, las del sistema
    print(f"Archivo: {archivo}\nSolo lectura. Cortar con Ctrl+C.")
    _escuchar(cliente, argumentos.remoto, argumentos.puerto or PUERTO_TLS, argumentos.duracion)
    return archivo


def _esperar(duracion_s: float | None, cortar: threading.Event) -> None:
    fin = time.monotonic() + duracion_s if duracion_s else None
    try:
        while not cortar.is_set() and (fin is None or time.monotonic() < fin):
            time.sleep(0.2)
    except KeyboardInterrupt:
        print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Captura MQTT del Automate 24V-4M (no publica nunca)")
    parser.add_argument("--remoto", metavar="HOST", help="Broker remoto con TLS, solo lectura (sin esto: mesa)")
    parser.add_argument("--ca", help="Certificado de la CA del broker remoto (por defecto, las del sistema)")
    parser.add_argument("--salida", help="Archivo .jsonl (por defecto, reports/captura_automate_<fecha>.jsonl)")
    parser.add_argument("--puerto", type=int, help=f"Mesa: {PUERTO_POR_DEFECTO}. Remoto: {PUERTO_TLS}")
    parser.add_argument("--ip-escucha", default="0.0.0.0", help="IP local donde escucha el broker descartable")
    parser.add_argument("--clave", help="Clave descartable del usuario 'banco' (por defecto, al azar)")
    parser.add_argument("--topico", default=TOPICO_POR_DEFECTO, help="Filtro; usar '#' si se renombraron los tópicos")
    parser.add_argument("--duracion", type=float, help="Segundos de captura (por defecto, hasta Ctrl+C)")
    argumentos = parser.parse_args()
    archivo = capturar_remoto(argumentos) if argumentos.remoto else capturar(argumentos)
    total = sum(1 for _ in archivo.open(encoding="utf-8"))
    print(f"[OK] {total} mensajes en {archivo}")
    if total == 0:
        pista = "usuario, tópico y que el equipo publique" if argumentos.remoto else "el .broker.log y el firewall"
        print(f"[!] No llegó nada: revisar {pista}", file=sys.stderr)


if __name__ == "__main__":
    main()
