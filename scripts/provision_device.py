#!/usr/bin/env python3
"""
Herramienta de Aprovisionamiento de Medidores Powermeter para Datamaq
Permite alternar entre el servidor de Datamaq Telemetry y el servidor oficial de Powermeter.
"""

import argparse
import base64
import json
import os
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.credenciales_equipo import (
    agregar_argumento_password_rechazado,
    obtener_contrasena_equipo,
    rechazar_password_por_cli,
)

ESPERA_LECTURA_S = 10
# Con 10 s, el primer envío a un PowermetSMART V5 quedó a medias (#549). Cuánto tarda el equipo no está medido.
ESPERA_ESCRITURA_S = 60
AVISO_ENVIO_INCOMPLETO = (
    "[!] Sin respuesta del equipo: la configuración puede haber quedado a medias. "
    "Repetir el mismo comando completo (se puede dar más tiempo con --espera-s)."
)


def make_request(url, method="GET", data=None, user="admin", password=None, espera_s=None):
    if not password:
        raise ValueError("Falta la contraseña del medidor (variable de entorno DATAMAQ_DEVICE_PASSWORD).")
    auth_str = base64.b64encode(f"{user}:{password}".encode()).decode("utf-8")
    headers = {
        "Authorization": f"Basic {auth_str}",
        "User-Agent": "Datamaq-Provision-Tool/1.0",
        "Accept": "application/json",
    }
    body = None
    if data is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(data).encode("utf-8")

    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    if espera_s is None:
        espera_s = ESPERA_LECTURA_S if method == "GET" else ESPERA_ESCRITURA_S
    try:
        with urllib.request.urlopen(req, timeout=espera_s) as resp:
            content = resp.read().decode("utf-8", errors="ignore")
            try:
                return resp.status, json.loads(content)
            except Exception:
                return resp.status, content
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="ignore") if hasattr(e, "read") else ""
        return e.code, err_body
    except Exception as e:
        return 0, str(e)


def show_status(host, user, password):
    print(f"[*] Consultando estado de Powermeter en http://{host}/ ...")
    status_code, info = make_request(f"http://{host}/status.json", user=user, password=password)
    if status_code != 200:
        print(f"[!] Error al consultar estado (HTTP {status_code}): {info}")
        return

    dev = info.get("device_info", {})
    mqtt = info.get("mqtt", {})
    wifi = info.get("wifi_sta", {})

    print("\n" + "=" * 55)
    print("           ESTADO ACTUAL DEL MEDIDOR")
    print("=" * 55)
    print(f"• Dispositivo:      {dev.get('device_name')} (S/N: {dev.get('serial_number')})")
    print(f"• Modelo:           {dev.get('device_model')} - Hardware: {dev.get('hw_model')}")
    print(f"• Firmware:         {dev.get('device_fw')}")
    print(f"• MAC / Client ID:  {wifi.get('mac')}")
    print(f"• Wi-Fi STA:        Conectado={wifi.get('connected')} | IP={wifi.get('ip')} | Señal={wifi.get('quality')}%")
    print(
        f"• Broker MQTT:      {mqtt.get('broker_host')}:{mqtt.get('broker_port')} (Conectado={mqtt.get('connected')})"
    )
    print("=" * 55)
    _diagnosticar(wifi, mqtt)
    print()


def _diagnosticar(wifi, mqtt):
    """Traduce el status.json a un veredicto: ¿falló el Wi-Fi o falló el broker?"""
    wifi_ok = bool(wifi.get("connected"))
    mqtt_ok = bool(mqtt.get("connected"))

    if not wifi_ok:
        print("[!] DIAGNÓSTICO: el equipo NO está asociado a la red Wi-Fi.")
        print("    El fallo es de red local, no del servidor. Revisar SSID/clave y que")
        print("    la red sea 2.4 GHz WPA2 (el ESP32 no soporta 5 GHz ni WPA3-only).")
        return

    calidad = wifi.get("quality")
    if isinstance(calidad, (int, float)) and calidad < 40:
        print(f"[!] ADVERTENCIA: señal Wi-Fi baja ({calidad}%). Esperables cortes por keepalive.")

    if not mqtt_ok:
        print("[!] DIAGNÓSTICO: Wi-Fi OK pero el broker MQTT rechaza o no responde.")
        print(f"    IP asignada: {wifi.get('ip')} | Broker: {mqtt.get('broker_host')}:{mqtt.get('broker_port')}")
        print("    Verificar puerto 8883 + TLS-SERVER-AUTH + usuario/contraseña + certificado CA.")
        print("    Contrastar con el log del broker: ./scripts/logs.sh --mqtt --device")
        return

    print("[✓] DIAGNÓSTICO: Wi-Fi y MQTT conectados. El equipo está reportando.")


def _homoglifos(texto):
    """Devuelve los caracteres no ASCII de `texto` como (posición, nombre Unicode, codepoint).

    Una passphrase WPA2 se deriva de sus bytes: un homóglifo (p. ej. GREEK CAPITAL LETTER MU,
    U+039C, en lugar de la `M` ASCII) produce un PSK distinto y la asociación falla en silencio,
    sin ninguna pista visual. Es exactamente lo que dejó fuera de línea al medidor
    `D48C49F03564` (ver la documentación operativa, en repo privado).
    """
    return [(i, unicodedata.name(c, "?"), hex(ord(c))) for i, c in enumerate(texto) if not c.isascii()]


def auditar_wifi(host, user, password):
    """Audita las redes Wi-Fi guardadas sin revelar las contraseñas."""
    print(f"[*] Auditando redes Wi-Fi guardadas en http://{host}/ ...")
    code, info = make_request(f"http://{host}/lan_config.json", user=user, password=password)
    if code != 200:
        print(f"[!] Error al leer lan_config.json (HTTP {code}): {info}")
        return False

    redes = [r for r in info.get("wifi_sta", []) if r.get("ssid")]
    if not redes:
        print("[!] El equipo no tiene ninguna red Wi-Fi configurada.")
        return False

    limpio = True
    for r in redes:
        ssid = r.get("ssid", "")
        clave = r.get("password") or ""
        print(f"\n  • SSID: {ssid!r} (slot {r.get('id')}) — clave de {len(clave)} caracteres")

        for etiqueta, valor in (("SSID", ssid), ("contraseña", clave)):
            raros = _homoglifos(valor)
            if raros:
                limpio = False
                print(f"    [!] {etiqueta}: {len(raros)} carácter(es) NO ASCII — la asociación va a fallar:")
                for pos, nombre, cp in raros:
                    print(f"        posición {pos}: {nombre} ({cp})")

        if not clave:
            print("    [!] contraseña vacía (solo válido si la red es abierta)")

    if limpio:
        print("\n[✓] Todas las credenciales Wi-Fi son ASCII puro.")
    else:
        print("\n[!] Corregí los caracteres marcados desde la web del equipo (sección Wi-Fi).")
    return limpio


def _validar_config(mqtt_cfg, ca_cert):
    """Rechaza combinaciones que el broker de Datamaq no puede aceptar.

    El broker (`/etc/mosquitto/conf.d/datamaq.conf`) tiene `allow_anonymous false` y
    expone el 1883 solo en loopback: un perfil sin credenciales, o apuntando al 1883,
    deja al medidor sin poder conectar nunca.
    """
    errores = []
    puerto = int(mqtt_cfg.get("broker_port") or 0)
    seguridad = (mqtt_cfg.get("security") or "").upper()
    usuario = mqtt_cfg.get("username") or ""
    clave = mqtt_cfg.get("password") or ""
    host = mqtt_cfg.get("broker_host") or ""

    if puerto == 1883 and host not in ("127.0.0.1", "localhost"):
        errores.append(
            "Puerto 1883: el broker solo lo escucha en 127.0.0.1. Desde el medidor usar 8883 con TLS-SERVER-AUTH."
        )

    if seguridad == "NO-SECURITY" and puerto == 8883:
        errores.append("El puerto 8883 exige TLS: usar --security TLS-SERVER-AUTH.")

    if not usuario or not clave:
        errores.append(
            "Faltan credenciales MQTT (el broker no acepta anónimos). "
            "Pasar --mqtt-username/--mqtt-password o exportar MQTT_PASSWORD."
        )

    if seguridad.startswith("TLS") and not ca_cert:
        errores.append("Modo TLS sin certificado CA: el equipo no podrá validar al broker.")

    if errores:
        print("[!] Configuración inválida, no se envía nada al equipo:")
        for e in errores:
            print(f"    - {e}")
        return False

    return True


def apply_profile(
    host,
    profile_name,
    custom_host=None,
    custom_port=None,
    custom_security=None,
    custom_username=None,
    custom_password=None,
    custom_ca_file=None,
    user="admin",
    password=None,
    reboot=False,
    espera_s=None,
):
    script_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.abspath(os.path.join(script_dir, ".."))

    if profile_name == "datamaq":
        profile_file = os.path.join(project_root, "profiles", "datamaq_server.json")
    elif profile_name in ("powermeter-official", "powermeter_official", "official"):
        profile_file = os.path.join(project_root, "profiles", "powermeter_official.json")
    else:
        profile_file = profile_name

    if not os.path.exists(profile_file):
        print(f"[!] Archivo de perfil no encontrado: {profile_file}")
        sys.exit(1)

    with open(profile_file, encoding="utf-8") as f:
        profile = json.load(f)

    mqtt_cfg = profile.get("mqtt_config", {})
    ca_cert = profile.get("mqtt_ca_certificate", "")

    # CA embebida por referencia: el perfil apunta a un PEM del repo en vez de inlinearlo.
    ca_ref = profile.get("mqtt_ca_certificate_file")
    if not ca_cert and ca_ref:
        ca_path = ca_ref if os.path.isabs(ca_ref) else os.path.join(project_root, ca_ref)
        if os.path.exists(ca_path):
            with open(ca_path, encoding="utf-8") as f:
                ca_cert = f.read().strip()
        else:
            print(f"[!] El perfil referencia un CA inexistente: {ca_path}")
            sys.exit(1)

    # Sobrescribir con argumentos CLI si se proveyeron
    if custom_host:
        mqtt_cfg["broker_host"] = custom_host
    if custom_port:
        mqtt_cfg["broker_port"] = int(custom_port)
    if custom_security:
        mqtt_cfg["security"] = custom_security
    if custom_username:
        mqtt_cfg["username"] = custom_username
    if custom_password:
        mqtt_cfg["password"] = custom_password
    if custom_ca_file:
        with open(custom_ca_file, encoding="utf-8") as f:
            ca_cert = f.read().strip()

    if not _validar_config(mqtt_cfg, ca_cert):
        sys.exit(1)

    print(f"[*] Aplicando perfil '{profile.get('_description', profile_name)}' a http://{host}/ ...")
    print(f"    - Broker Host: {mqtt_cfg.get('broker_host')}")
    print(f"    - Broker Port: {mqtt_cfg.get('broker_port')}")
    print(f"    - Seguridad:   {mqtt_cfg.get('security')}")
    print(f"    - Usuario:     {mqtt_cfg.get('username') or '(anónimo)'}")
    print(f"    - CA TLS:      {'incluida' if ca_cert else '(ninguna)'}")

    # 1. Enviar configuración MQTT
    code, res = make_request(
        f"http://{host}/mqtt_config.json",
        method="POST",
        data=mqtt_cfg,
        user=user,
        password=password,
        espera_s=espera_s,
    )
    if code not in (200, 204):
        print(f"[!] Error al enviar mqtt_config.json (HTTP {code}): {res}")
        if code == 0:
            print(AVISO_ENVIO_INCOMPLETO)
        return False
    print("  [+] Configuración MQTT actualizada.")

    # 2. Enviar Certificado CA (solo si tenemos uno: un POST vacío BORRA el CA del equipo)
    if ca_cert:
        # El equipo exige username/password en TODOS los POST de endpoints mqtt_*, no solo en
        # mqtt_config.json (protección propia del firmware contra tampering sin credenciales;
        # así lo hace la UI web oficial, ver home.html: "Agrego el username y el password a
        # todos los posteos a los endpoints de mqtt"). Sin esto, el equipo devuelve 422.
        ca_payload = {
            "ca_certificate": ca_cert,
            "username": mqtt_cfg.get("username", ""),
            "password": mqtt_cfg.get("password", ""),
        }
        code_ca, res_ca = make_request(
            f"http://{host}/mqtt_ca_certificate_config.json",
            method="POST",
            data=ca_payload,
            user=user,
            password=password,
            espera_s=espera_s,
        )
        if code_ca in (200, 204):
            print("  [+] Certificado CA MQTT actualizado.")
        else:
            print(f"[!] Error al enviar el certificado CA (HTTP {code_ca}): {res_ca}")
            if code_ca == 0:
                print(AVISO_ENVIO_INCOMPLETO)
            return False
    else:
        print("  [i] Sin certificado CA en el perfil: se conserva el que ya tiene el equipo.")

    print("\n[✓] ¡Perfil aplicado correctamente!")

    if reboot:
        print("[*] Reiniciando equipo para aplicar cambios...")
        make_request(
            f"http://{host}/reboot.json", method="POST", data={}, user=user, password=password, espera_s=espera_s
        )
        print("[✓] Petición de reinicio enviada.")
    else:
        print("[i] Sugerencia: reinicia el equipo desde la web o con --reboot para asegurar la conexión inmediata.")

    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Aprovisionamiento de Servidor en Powermeter (Datamaq vs Oficial)")
    parser.add_argument("--host", default="192.168.4.1", help="IP del Powermeter (default: 192.168.4.1)")
    parser.add_argument("--user", default="admin", help="Usuario HTTP Basic Auth (default: admin)")
    agregar_argumento_password_rechazado(parser)
    parser.add_argument("--status", action="store_true", help="Mostrar estado y broker actual del medidor")
    parser.add_argument(
        "--wifi-audit",
        action="store_true",
        help="Auditar las redes Wi-Fi guardadas buscando caracteres no ASCII (homóglifos) que rompen el PSK",
    )
    parser.add_argument("--profile", choices=["datamaq", "powermeter-official"], help="Perfil a aplicar")
    parser.add_argument("--broker-host", help="Sobrescribir Host del Broker (ej: IP o dominio de tu VPS)")
    parser.add_argument("--broker-port", type=int, help="Sobrescribir Puerto del Broker (ej: 1883 o 8883)")
    parser.add_argument("--security", help="Sobrescribir modo de seguridad (NO-SECURITY o TLS-SERVER-AUTH)")
    parser.add_argument("--mqtt-username", help="Usuario MQTT a enviar al medidor (sobrescribe el perfil)")
    parser.add_argument(
        "--mqtt-password",
        default=os.environ.get("MQTT_PASSWORD"),
        help="Contraseña MQTT a enviar al medidor (default: variable de entorno MQTT_PASSWORD)",
    )
    parser.add_argument("--mqtt-ca-file", help="Archivo PEM del certificado CA (raíz) para TLS-SERVER-AUTH")
    parser.add_argument("--reboot", action="store_true", help="Reiniciar el equipo tras aplicar la configuración")
    parser.add_argument(
        "--espera-s",
        type=float,
        help=f"Segundos de espera por cada envío al aplicar un perfil (default: {ESPERA_ESCRITURA_S})",
    )

    args = parser.parse_args()
    rechazar_password_por_cli(parser, args.password)
    if args.espera_s is not None and not args.espera_s > 0:
        parser.error("--espera-s tiene que ser mayor que cero")
    args.password = obtener_contrasena_equipo()

    if args.wifi_audit:
        sys.exit(0 if auditar_wifi(args.host, args.user, args.password) else 1)
    elif args.status:
        show_status(args.host, args.user, args.password)
    elif args.profile:
        ok = apply_profile(
            host=args.host,
            profile_name=args.profile,
            custom_host=args.broker_host,
            custom_port=args.broker_port,
            custom_security=args.security,
            custom_username=args.mqtt_username,
            custom_password=args.mqtt_password,
            custom_ca_file=args.mqtt_ca_file,
            user=args.user,
            password=args.password,
            reboot=args.reboot,
            espera_s=args.espera_s,
        )
        sys.exit(0 if ok else 1)
    else:
        show_status(args.host, args.user, args.password)
