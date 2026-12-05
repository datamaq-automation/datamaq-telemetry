"""scripts/captura_banco_automate.py — Captura lo que publica un Automate 24V-4M en la mesa (#539).

Levanta un broker Mosquitto descartable en esta máquina (usuario y clave al azar), se conecta solo a
127.0.0.1 y guarda cada mensaje, tal como llega, en un archivo JSON por líneas. No usa `.env`, la base ni el
broker de producción. Instrucciones: docs/captura_banco_automate.md.
"""

import argparse
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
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


def _suscribir(puerto: int, clave: str, topico: str, archivo: Path) -> mqtt.Client:
    def al_conectar(cliente, _datos, _flags, motivo, _propiedades=None) -> None:
        print(f"[=] Capturando '{topico}' ({motivo})")
        cliente.subscribe(topico, qos=1)

    def al_recibir(_cliente, _datos, mensaje) -> None:
        registro = registro_de_mensaje(mensaje.topic, mensaje.payload, bool(mensaje.retain), datetime.now(timezone.utc))
        with archivo.open("a", encoding="utf-8") as salida:
            salida.write(json.dumps(registro, ensure_ascii=False) + "\n")
        vista = registro.get("texto", f"<binario {registro['bytes']} bytes>")
        print(f"{registro['recibido_en'][11:23]}Z {mensaje.topic} {vista[:120]}", flush=True)

    cliente = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=f"captura-{secrets.token_hex(4)}")
    cliente.username_pw_set(USUARIO, clave)
    cliente.on_connect = al_conectar
    cliente.on_message = al_recibir
    cliente.connect("127.0.0.1", puerto)
    cliente.loop_start()
    return cliente


def capturar(argumentos: argparse.Namespace) -> Path:
    archivo = Path(argumentos.salida or f"reports/captura_automate_{datetime.now():%Y%m%d_%H%M%S}.jsonl").resolve()
    archivo.parent.mkdir(parents=True, exist_ok=True)
    archivo.touch()
    clave = argumentos.clave or secrets.token_hex(6)
    log = archivo.with_suffix(".broker.log")
    with tempfile.TemporaryDirectory(prefix="banco-automate-") as carpeta:
        broker = _iniciar_broker(Path(carpeta), argumentos.puerto, argumentos.ip_escucha, clave, log)
        cliente = None
        try:
            cliente = _suscribir(argumentos.puerto, clave, argumentos.topico, archivo)
            print(f"Configurar en el Automate: broker = IP de esta máquina, puerto {argumentos.puerto}, sin TLS")
            print(f"  usuario: {USUARIO}   clave: {clave}")
            print(f"Archivo: {archivo}\nCortar con Ctrl+C.")
            _esperar(argumentos.duracion)
        finally:
            if cliente is not None:
                cliente.loop_stop()
                cliente.disconnect()
            broker.terminate()
            broker.wait(timeout=10)
    return archivo


def _esperar(duracion_s: float | None) -> None:
    fin = time.monotonic() + duracion_s if duracion_s else None
    try:
        while fin is None or time.monotonic() < fin:
            time.sleep(0.2)
    except KeyboardInterrupt:
        print()


def main() -> None:
    parser = argparse.ArgumentParser(description="Captura MQTT de banco para el Automate 24V-4M (broker descartable)")
    parser.add_argument("--salida", help="Archivo .jsonl (por defecto, reports/captura_automate_<fecha>.jsonl)")
    parser.add_argument("--puerto", type=int, default=PUERTO_POR_DEFECTO)
    parser.add_argument("--ip-escucha", default="0.0.0.0", help="IP local donde escucha el broker descartable")
    parser.add_argument("--clave", help="Clave descartable del usuario 'banco' (por defecto, al azar)")
    parser.add_argument("--topico", default=TOPICO_POR_DEFECTO, help="Filtro; usar '#' si se renombraron los tópicos")
    parser.add_argument("--duracion", type=float, help="Segundos de captura (por defecto, hasta Ctrl+C)")
    archivo = capturar(parser.parse_args())
    total = sum(1 for _ in archivo.open(encoding="utf-8"))
    print(f"[OK] {total} mensajes en {archivo}")
    if total == 0:
        print(f"[!] No llegó nada: revisar {archivo.with_suffix('.broker.log')} y el firewall", file=sys.stderr)


if __name__ == "__main__":
    main()
