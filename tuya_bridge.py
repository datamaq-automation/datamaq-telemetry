"""tuya_bridge.py — Puente MQTT -> tinytuya para el interruptor Gralf GF-SMBOX-PLUS.

Escucha el tópico MQTT /control/tuya/smbox y activa/desactiva el interruptor
físico del Gralf usando tinytuya en red local (LAN control, puerto 6668).

Mensajes esperados en /control/tuya/smbox:
    {"accion": "alarma_sonora_on"}   → activa el interruptor (canal 1 ON)
    {"accion": "alarma_sonora_off"}  → desactiva el interruptor (canal 1 OFF)

Requisitos:
    - tinytuya >= 1.12  (ya instalado en .venv)
    - paho-mqtt         (ya instalado en .venv)
    - El dispositivo Gralf debe estar en la misma red local que este equipo.

Configuración (editar las constantes abajo o usar variables de entorno):
    GRALF_DEVICE_ID  → ID virtual de Tuya (eb9195f0784612c29cy6dd)
    GRALF_IP         → IP LOCAL LAN del dispositivo (NO la IP WAN/pública)
    GRALF_LOCAL_KEY  → Clave de 16 chars (obtener con extract_tuya_credentials.py)

Cómo obtener la IP LAN:
    1. Abrí Smart Life, entrá al dispositivo Gralf, Settings → Device Information
    2. O bien corré: .venv/Scripts/python.exe scripts/discover_tuya_devices.py

Cómo obtener el local_key:
    .venv/Scripts/python.exe scripts/extract_tuya_credentials.py

Uso:
    .venv/Scripts/python.exe tuya_bridge.py
    GRALF_IP=192.168.1.50 GRALF_LOCAL_KEY=abcd1234abcd1234 .venv/Scripts/python.exe tuya_bridge.py
"""

import json
import logging
import os
import sqlite3
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

try:
    import tinytuya
except ImportError:
    tinytuya = None

# ─── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("tuya_bridge")

# ─── Configuración del Gralf GF-SMBOX-PLUS ────────────────────────────────────
GRALF_DEVICE_ID = os.environ.get("GRALF_DEVICE_ID", "eb9195f0784612c29cy6dd")
GRALF_IP = os.environ.get("GRALF_IP", "")  # ← IP LAN del dispositivo
GRALF_LOCAL_KEY = os.environ.get("GRALF_LOCAL_KEY", "")  # ← local_key de 16 chars
GRALF_VERSION = float(os.environ.get("GRALF_VERSION", "3.3"))  # Protocolo Tuya

# ─── Configuración Tuya Cloud (fallback si no hay IP/local_key LAN) ───────────
TUYA_API_REGION = os.environ.get("TUYA_API_REGION", "sa")
TUYA_ACCESS_ID = os.environ.get("TUYA_ACCESS_ID", "")
TUYA_ACCESS_SECRET = os.environ.get("TUYA_ACCESS_SECRET", "")

# ─── Configuración MQTT ───────────────────────────────────────────────────────
MQTT_BROKER = os.environ.get("MQTT_BROKER_HOST", "127.0.0.1")
MQTT_PORT = int(os.environ.get("MQTT_BROKER_PORT", "1883"))
MQTT_TOPIC = "/control/tuya/smbox"
MQTT_CLIENT_ID = "tuya-bridge-gralf"

DB_PATH = Path(__file__).resolve().parent / "datamaq_telemetry.db"
tuya_lock = threading.Lock()


def sincronizar_estado_db(device_id: str, encendido: bool) -> None:
    """Sincroniza el estado físico real del interruptor en la tabla iot_actuators de SQLite."""
    if not DB_PATH.exists():
        return
    nuevo_estado = "ON" if encendido else "OFF"
    try:
        with sqlite3.connect(str(DB_PATH), timeout=5.0) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT status FROM iot_actuators WHERE tuya_device_id = ?",
                (device_id,),
            )
            fila = cursor.fetchone()
            if fila and fila[0] != nuevo_estado:
                ahora_iso = datetime.now(timezone.utc).isoformat()
                cursor.execute(
                    "UPDATE iot_actuators SET status = ?, updated_at = ? WHERE tuya_device_id = ?",
                    (nuevo_estado, ahora_iso, device_id),
                )
                conn.commit()
                log.info(f"🔄 Estado físico sincronizado en DB → {nuevo_estado} (device={device_id})")
    except Exception as e:
        log.debug(f"No se pudo sincronizar estado en DB para {device_id}: {e}")


def consultar_y_sincronizar_estado_fisico(dispositivo, device_id: str = GRALF_DEVICE_ID) -> None:
    """Consulta el estado físico por LAN (DPS 1) y actualiza SQLite si hubo cambio manual."""
    if dispositivo is None or not hasattr(dispositivo, "status") or hasattr(dispositivo, "sendcommand"):
        return
    try:
        with tuya_lock:
            estado_raw = dispositivo.status()
        if isinstance(estado_raw, dict):
            dps = estado_raw.get("dps")
            if dps is None and isinstance(estado_raw.get("data"), dict):
                dps = estado_raw["data"].get("dps")
            if isinstance(dps, dict) and "1" in dps:
                encendido = bool(dps["1"])
                sincronizar_estado_db(device_id, encendido)
    except Exception as e:
        log.debug(f"Error consultando status físico de {device_id}: {e}")


def loop_sincronizacion_fisica(dispositivo) -> None:
    """Hilo daemon que monitorea cambios manuales en el botón físico del interruptor Gralf."""
    while True:
        consultar_y_sincronizar_estado_fisico(dispositivo, GRALF_DEVICE_ID)
        time.sleep(2.5)


# ─── Control del dispositivo Gralf ───────────────────────────────────────────


def crear_dispositivo_tuya():
    """Crea la instancia tinytuya (LAN o Cloud) del Gralf. Valida config antes de conectar."""
    try:
        import tinytuya
    except ImportError:
        log.error("tinytuya no está instalado. Corré: .venv/bin/pip install tinytuya")
        sys.exit(1)

    ip_actual = GRALF_IP
    version_actual = GRALF_VERSION

    if not ip_actual and GRALF_LOCAL_KEY and len(GRALF_LOCAL_KEY) == 16:
        log.info(f"Buscando IP LAN para el dispositivo Tuya {GRALF_DEVICE_ID}...")
        try:
            encontrado = tinytuya.find_device(dev_id=GRALF_DEVICE_ID)
            if encontrado and isinstance(encontrado, dict) and encontrado.get("ip"):
                ip_actual = encontrado["ip"]
                if encontrado.get("version"):
                    try:
                        version_actual = float(encontrado["version"])
                    except Exception:
                        pass
                log.info(f"✅ Dispositivo Gralf descubierto en LAN → IP={ip_actual} v{version_actual}")
        except Exception as e:
            log.warning(f"No se pudo autodescubrir IP de {GRALF_DEVICE_ID}: {e}")

    if ip_actual and GRALF_LOCAL_KEY and len(GRALF_LOCAL_KEY) == 16:
        dispositivo = tinytuya.OutletDevice(
            dev_id=GRALF_DEVICE_ID,
            address=ip_actual,
            local_key=GRALF_LOCAL_KEY,
            version=version_actual,
        )
        dispositivo.set_socketTimeout(5)
        log.info(f"Dispositivo Gralf configurado (LAN) → ID={GRALF_DEVICE_ID} IP={ip_actual} v{version_actual}")
        return dispositivo

    if TUYA_ACCESS_ID and TUYA_ACCESS_SECRET:
        try:
            cloud = tinytuya.Cloud(
                apiRegion=TUYA_API_REGION,
                apiKey=TUYA_ACCESS_ID,
                apiSecret=TUYA_ACCESS_SECRET,
            )
            log.info(f"Dispositivo Gralf configurado (Cloud API) → ID={GRALF_DEVICE_ID} region={TUYA_API_REGION}")
            return cloud
        except Exception as e:
            log.error(f"Error al inicializar tinytuya.Cloud: {e}")
            return None

    if not ip_actual:
        log.warning("GRALF_IP no detectada y TUYA_ACCESS_ID no configurado. Operando en modo SIMULADO.")
    elif not GRALF_LOCAL_KEY or len(GRALF_LOCAL_KEY) != 16:
        log.warning("GRALF_LOCAL_KEY no configurado o inválido (debe tener 16 chars). Operando en modo SIMULADO.")
    return None


def activar_gralf(dispositivo) -> bool:
    """Activa el interruptor (canal 1 ON). Retorna True si ok."""
    if dispositivo is None:
        log.warning("Dispositivo no configurado — comando ignorado (modo SIMULADO)")
        log.info("🔴 [SIMULADO] ACTIVAR ALARMA — sirena/baliza ON")
        return False
    try:
        with tuya_lock:
            if hasattr(dispositivo, "sendcommand"):
                result = dispositivo.sendcommand(
                    GRALF_DEVICE_ID,
                    {"commands": [{"code": "switch_1", "value": True}]},
                )
            else:
                result = dispositivo.turn_on(switch=1)
        log.info(f"✅ GRALF ACTIVADO (ON) → respuesta: {result}")
        if not (isinstance(result, dict) and "Error" in result):
            sincronizar_estado_db(GRALF_DEVICE_ID, True)
        return True
    except Exception as e:
        log.error(f"Error al ACTIVAR el Gralf: {e}")
        return False


def desactivar_gralf(dispositivo) -> bool:
    """Desactiva el interruptor (canal 1 OFF). Retorna True si ok."""
    if dispositivo is None:
        log.warning("Dispositivo no configurado — comando ignorado (modo SIMULADO)")
        log.info("🟢 [SIMULADO] DESACTIVAR ALARMA — sirena/baliza OFF")
        return False
    try:
        with tuya_lock:
            if hasattr(dispositivo, "sendcommand"):
                result = dispositivo.sendcommand(
                    GRALF_DEVICE_ID,
                    {"commands": [{"code": "switch_1", "value": False}]},
                )
            else:
                result = dispositivo.turn_off(switch=1)
        log.info(f"✅ GRALF DESACTIVADO (OFF) → respuesta: {result}")
        if not (isinstance(result, dict) and "Error" in result):
            sincronizar_estado_db(GRALF_DEVICE_ID, False)
        return True
    except Exception as e:
        log.error(f"Error al DESACTIVAR el Gralf: {e}")
        return False


# ─── MQTT ─────────────────────────────────────────────────────────────────────


def construir_cliente_mqtt(dispositivo):
    """Construye el cliente MQTT con los callbacks definidos."""
    try:
        import paho.mqtt.client as mqtt
        from paho.mqtt.enums import CallbackAPIVersion
    except ImportError:
        log.error("paho-mqtt no está instalado. Corré: .venv/bin/pip install paho-mqtt")
        sys.exit(1)

    client = mqtt.Client(
        CallbackAPIVersion.VERSION2,
        client_id=MQTT_CLIENT_ID,
        clean_session=True,
    )

    def on_connect(c, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            log.info(f"Conectado al broker MQTT {MQTT_BROKER}:{MQTT_PORT}")
            c.subscribe(MQTT_TOPIC, qos=1)
            log.info(f"Suscripto a: {MQTT_TOPIC}")
        else:
            log.error(f"Error de conexión MQTT: {reason_code}")

    def on_message(c, userdata, msg):
        """Procesa mensajes del backend y actúa sobre el Gralf."""
        ts = datetime.now(timezone.utc).strftime("%H:%M:%S")
        raw = msg.payload.decode("utf-8", errors="replace")
        log.info(f"[{ts}] Mensaje recibido en {msg.topic}: {raw}")

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            log.warning(f"Payload no es JSON válido: {raw!r}")
            return

        accion = (data.get("accion") or data.get("comando") or "").strip().lower()

        # Soporte multi-dispositivo dinámico por payload MQTT
        dev_id = data.get("device_id") or GRALF_DEVICE_ID
        ip_lan = data.get("ip") or data.get("ip_lan") or GRALF_IP
        lkey = data.get("local_key") or GRALF_LOCAL_KEY

        target_disp = dispositivo
        if tinytuya and dev_id != GRALF_DEVICE_ID and ip_lan and lkey:
            try:
                target_disp = tinytuya.OutletDevice(dev_id, ip_lan, lkey)
                target_disp.set_version(float(data.get("protocol_version", "3.4")))
            except Exception as e:
                log.warning(f"Error instanciando dispositivo dinámico {dev_id}: {e}")
                target_disp = dispositivo

        if accion in ("alarma_sonora_on", "on", "activar"):
            activar_gralf(target_disp)
        elif accion in ("alarma_sonora_off", "off", "desactivar"):
            desactivar_gralf(target_disp)
        else:
            log.warning(f"Acción desconocida: {accion!r} — ignorada. (Esperado: on/off/activar/desactivar)")

    def on_disconnect(c, userdata, disconnect_flags, reason_code, properties=None):
        if reason_code != 0:
            log.warning(f"Desconectado inesperadamente (código {reason_code}). Reconectando en 5s...")

    client.on_connect = on_connect
    client.on_message = on_message
    client.on_disconnect = on_disconnect

    return client


def main() -> None:
    modo_cloud = bool(TUYA_ACCESS_ID and TUYA_ACCESS_SECRET)
    modo_lan = bool(GRALF_IP and GRALF_LOCAL_KEY and len(GRALF_LOCAL_KEY) == 16)
    print(f"\n{'=' * 65}")
    print("  TUYA BRIDGE — Gralf GF-SMBOX-PLUS")
    print(f"  Device ID : {GRALF_DEVICE_ID}")
    print(
        f"  IP LAN    : {GRALF_IP or ('☁️  Usando Tuya Cloud' if modo_cloud else '⚠️  NO CONFIGURADA (modo simulado)')}"
    )
    print(
        f"  Local Key : {'*' * 16 if GRALF_LOCAL_KEY else ('☁️  Usando Tuya Cloud' if modo_cloud else '⚠️  NO CONFIGURADA (modo simulado)')}"
    )
    print(f"  MQTT      : {MQTT_BROKER}:{MQTT_PORT} → {MQTT_TOPIC}")
    print(f"{'=' * 65}\n")

    if not modo_lan and not modo_cloud:
        print("⚠️  MODO SIMULADO: El Gralf no será controlado físicamente.")
        print("   Los comandos se imprimirán en consola pero no se enviarán.")
        print("   Para control real, configurá GRALF_IP + GRALF_LOCAL_KEY o TUYA_ACCESS_ID + TUYA_ACCESS_SECRET.\n")

    dispositivo = crear_dispositivo_tuya()

    if dispositivo is not None and hasattr(dispositivo, "status") and not hasattr(dispositivo, "sendcommand"):
        consultar_y_sincronizar_estado_fisico(dispositivo, GRALF_DEVICE_ID)
        threading.Thread(
            target=loop_sincronizacion_fisica,
            args=(dispositivo,),
            daemon=True,
        ).start()

    client = construir_cliente_mqtt(dispositivo)

    # ─── Conexión con reintentos ───────────────────────────────────────────
    intentos = 0
    while True:
        try:
            client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
            break
        except Exception as e:
            intentos += 1
            log.error(f"No se pudo conectar al broker MQTT ({e}). Reintento {intentos} en 5s...")
            time.sleep(5)
            if intentos >= 10:
                log.error("No se pudo conectar después de 10 intentos. Abortando.")
                sys.exit(1)

    log.info("Bridge activo. Esperando comandos del backend (Ctrl+C para salir)...")

    try:
        client.loop_forever()
    except KeyboardInterrupt:
        log.info("Tuya Bridge detenido por el usuario.")
    finally:
        client.disconnect()
        log.info("Desconectado del broker MQTT.")


if __name__ == "__main__":
    main()
