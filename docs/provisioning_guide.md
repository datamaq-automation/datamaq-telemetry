# Guía de Aprovisionamiento de Medidores Powermeter para Clientes Datamaq

Esta guía explica cómo configurar los medidores de energía **Powermeter** que Datamaq instala para sus clientes, asegurando que la telemetría reporte directamente al **servidor propio Datamaq Telemetry en el VPS**, y cómo restaurar la configuración oficial si fuese necesario.

> [!IMPORTANT]
> **La configuración del broker cambió el 2026-08-18** (TLS obligatorio + autenticación). Las
> instrucciones previas de esta guía (`puerto 1883`, `NO-SECURITY`, usuario vacío) **ya no
> funcionan** y dejan al medidor sin poder conectar nunca. Ver
> `docs/troubleshooting-conectividad-dispositivos.md` (documentación operativa en repo privado).

---

## 🔒 Configuración obligatoria del broker (fuente de verdad)

Definida en el VPS en `/etc/mosquitto/conf.d/datamaq.conf` (extracto; `deploy/mosquitto/mosquitto.conf` de este
repo es otra configuración, no la del VPS: abre el 1883 y el 9001 a todas las interfaces):

```
allow_anonymous false
password_file /etc/mosquitto/passwd
listener 1883 127.0.0.1     ← SOLO loopback: inalcanzable desde un medidor
listener 8883 0.0.0.0       ← el único puerto MQTT al que puede conectar un medidor
cafile   /etc/mosquitto/certs/fullchain.pem
certfile /etc/mosquitto/certs/fullchain.pem
keyfile  /etc/mosquitto/certs/privkey.pem
```

Por lo tanto, **todo medidor debe configurarse así y no hay alternativa válida**:

| Parámetro | Valor |
|---|---|
| Broker Host | `mqtt.datamaq.com.ar` |
| Puerto | `8883` |
| Seguridad | `TLS-SERVER-AUTH` |
| Certificado CA | **ISRG Root X1** (Let's Encrypt) — [`isrg_root_x1.pem`](../isrg_root_x1.pem) en la raíz del repo |
| Usuario MQTT | `datamaq_device` |
| Contraseña MQTT | la clave de `datamaq_device`, que **no** es la de `MQTT_PASSWORD` del `.env` (esa es la de `datamaq-backend`, desde el hardening del 2026-11-03). Se entrega fuera del repo (**no se versiona**). |
| Client ID | la MAC del equipo, mayúsculas sin separadores (ej. `D48C49F03564`) |
| Keepalive Wi-Fi | `30` s |

El certificado del broker es Let's Encrypt para `CN=mqtt.datamaq.com.ar`; **se renueva cada 90 días**, así que el host configurado en el medidor debe ser el dominio, nunca la IP (con IP falla la validación del nombre).

---

### Puertos vistos desde un medidor

| Puerto TCP | Estado | ¿Configurarlo en un equipo? |
|---|---|---|
| `8883` | Expuesto, TLS | **Sí, es el único** |
| `1883` | El broker lo escucha solo en `127.0.0.1` | No |
| `8884` | El VPS lo redirige a `8883`, pero desde afuera no llegaba nada al 2026-12-05 (causa sin confirmar; datamaq-automation/datamaq#246) | No |
| `443` | No es un puerto del broker | No |

El `8884` del perfil `powermeter_official` es el del broker del fabricante, no el de Datamaq.

---

## 🌐 Antes de configurar: salida de red en planta

Probar **antes de tocar el equipo** que la red que va a usar (la misma Wi-Fi o el mismo cableado) deja salir al
broker. En una visita de instalación, una Wi-Fi de planta bloqueaba la salida `8883` y `1883` (`443` y `8884`
salían), y los equipos solo conectaron con los datos móviles de un celular.

Con la laptop conectada a **esa** red (no al Wi-Fi propio del equipo ni a un celular), desde la raíz del repo:

```bash
timeout 15 openssl s_client -connect mqtt.datamaq.com.ar:8883 -servername mqtt.datamaq.com.ar \
  -CAfile isrg_root_x1.pem -no-CApath -no-CAstore \
  -verify_hostname mqtt.datamaq.com.ar -verify_return_error -brief </dev/null
echo "código de salida: $?"
```

| Resultado | Qué significa |
|---|---|
| `Verification: OK` y código `0` | La red deja salir al broker y el certificado valida desde la laptop |
| Código `124` o error de conexión | No se llega al `8883`: comprobar que la laptop tenga internet y pedir a quien administra la red que permita la salida TCP `8883` a `mqtt.datamaq.com.ar` |
| Conecta, pero falla la verificación | Hay algo en el medio (proxy o inspección TLS) o cambió el certificado: no configurar el equipo y avisar |

- **El `1883` no sirve como prueba contra nuestro broker:** no está expuesto, así que falla desde cualquier red.
  Si la red bloquea el `8883`, cambiar el equipo a `1883` no es una salida.
- La prueba no cubre NTP (UDP `123`), que los equipos pueden necesitar para la hora; verificarlo aparte.
- No prueba que el equipo acepte el certificado: eso se confirma con `--status` y en el log del broker.
- Si la red no se puede abrir, resolverlo (otra red o salida propia) antes de apuntar el equipo.

---

## 🎯 Resumen de Perfiles

Perfiles predefinidos en [`profiles/`](../profiles):

1. **`profiles/datamaq_server.json` (Producción Datamaq):** `mqtt.datamaq.com.ar:8883`,
   `TLS-SERVER-AUTH`, usuario `datamaq_device`, CA resuelta desde `isrg_root_x1.pem`.
   La contraseña queda vacía a propósito y debe inyectarse al aplicar el perfil.
2. **`profiles/powermeter_official.json` (Fábrica Oficial):** `mqtt.powermeter.com.ar:8884`,
   `TLS-SERVER-AUTH` con la CA propia de Powermeter (embebida en el perfil).

---

## 🚀 Método 1: Aprovisionamiento Automatizado (Recomendado)

Conectado a la red Wi-Fi del propio equipo (SSID `Powermeter-<MAC>`, gateway `192.168.4.1`):

### 1. Conectar el medidor al servidor Datamaq

```bash
export MQTT_PASSWORD='<contraseña de datamaq_device>'
python3 scripts/provision_device.py --profile datamaq --reboot
```

El script **valida antes de enviar nada** y aborta si la combinación no puede funcionar
(puerto 1883, TLS sin CA, o credenciales faltantes). También podés sobrescribir puntualmente:
`--broker-host`, `--broker-port`, `--security`, `--mqtt-username`, `--mqtt-password`, `--mqtt-ca-file`.

**Equipos lentos para guardar:** el script espera hasta 60 s por cada envío (las consultas, 10 s). Con 10 s, el primer
envío a un PowermetSMART V5 quedó a medias; cuánto tarda el equipo no está medido. Si avisa que no hubo respuesta,
**repetir el mismo comando completo** (el certificado CA se envía después de la configuración MQTT, así que puede
haber quedado sin cargar). Para dar más tiempo: `--espera-s 120`.

### 2. Verificar el estado de conexión

```bash
python3 scripts/provision_device.py --status
```

Devuelve el `status.json` del equipo **y un diagnóstico explícito** que distingue las dos causas
posibles de "no reporta": Wi-Fi no asociado vs. Wi-Fi OK pero broker rechazando.

### 3. Auditar las credenciales Wi-Fi guardadas

```bash
python3 scripts/provision_device.py --wifi-audit
```

Marca cualquier carácter **no ASCII** en el SSID o en la contraseña. Un homóglifo (la MU griega
U+039C en lugar de la `M` ASCII, por ejemplo) produce un PSK distinto y el equipo no se asocia
nunca, sin mensaje de error. Se cuela al copiar la clave desde un documento o un chat, y fue la
causa del incidente del 2026-09-01.

### 4. (Opcional) Restaurar al servidor oficial de Powermeter

```bash
python3 scripts/provision_device.py --profile powermeter-official --reboot
```

---

## 🖥️ Método 2: Configuración Manual desde la Interfaz Web

Desde el navegador en `http://192.168.4.1/home.html`:

1. Credenciales web del equipo: usuario `admin`, contraseña `<contraseña de fábrica, ver gestor>` (cada medidor tiene la suya, en el gestor de contraseñas). Los scripts la leen de la variable de entorno
   `DATAMAQ_DEVICE_PASSWORD` o la piden por terminal; no la aceptan como argumento:
   `DATAMAQ_DEVICE_PASSWORD="$(bw get password medidor-<MAC>)" python scripts/provision_device.py --status`.
2. Sección **MQTT**:
   * **Habilitar MQTT:** `Activado`
   * **Tópicos extendidos:** `Activado`
   * **Broker Host:** `mqtt.datamaq.com.ar`
   * **Puerto:** `8883`
   * **Seguridad:** `TLS-SERVER-AUTH`
   * **Client ID:** la MAC del equipo (ej. `D48C49F03564`)
   * **Usuario:** `datamaq_device`
   * **Contraseña:** la clave de `datamaq_device` (no la de `MQTT_PASSWORD` del `.env` de producción, que es la de `datamaq-backend`)
3. Sección **Certificado CA MQTT:** pegar el contenido de `isrg_root_x1.pem`.
4. **Guardar MQTT** y luego reiniciar el equipo desde la sección **Reinicio**.

> [!WARNING]
> Guardar el certificado CA vacío **borra** el CA que el equipo tenía y rompe el TLS. Si sólo
> vas a cambiar host/puerto/credenciales, no toques ese campo. (`provision_device.py` ya
> contempla esto y omite el POST del CA cuando no tiene uno para enviar.)

---

## ✅ Verificación desde el servidor

```bash
# Eventos de medidores en el broker, sin el ruido de escáneres de internet
./scripts/logs.sh --mqtt --device

# Un equipo puntual
./scripts/logs.sh --mqtt --device D48C49F03564
```

Una conexión sana se ve así:

```
<epoch>: New connection from <IP pública del cliente> on port 8883.
<epoch>: New client connected from <IP> as D48C49F03564 (p2, c1, k30, u'datamaq_device').
```

---

## 📊 Auto-registro en la Plataforma Datamaq

Cuando el equipo se reinicie y se conecte:

1. Publicará en `m/wifi/{MAC}/add` y `m/wifi/{MAC}/status`.
2. El worker de Datamaq creará el registro en la tabla `devices` de MySQL con su número de serie, modelo y firmware.
3. Las mediciones instantáneas (`/inst`) y de energía (`/acc`) comenzarán a persistirse de inmediato.
