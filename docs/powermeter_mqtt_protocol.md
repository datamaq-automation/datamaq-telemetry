# Especificación de Protocolo MQTT — Medidores Powermeter

Este documento detalla el protocolo de comunicación MQTT implementado por los medidores de energía **Powermeter** (SmartPlus, Home, Pro, Solar, Automate) y cómo la plataforma **Datamaq Telemetry** procesa e ingesta sus datos.

---

## 1. Arquitectura de Conexión

```
┌─────────────────────────┐              ┌─────────────────────────┐
│   Powermeter (ESP32)    │              │   Datamaq Telemetry     │
│                         │              │   (VPS / Servidor)      │
│  Publica:               │   MQTT       │                         │
│  - inst, acc, status    ├─────────────►│   Mosquitto Broker      │
│                         │  QoS: 1      │         │               │
│  Suscribe:              │  Keepalive:  │         ▼               │
│  - conf/com             │  30s         │   Worker Ingesta FastAPI│
│                         │◄─────────────┤   (Paho-MQTT + MySQL)   │
└─────────────────────────┘              └─────────────────────────┘
```

* **Client ID:** Identificador único basado en la dirección MAC del ESP32 en mayúsculas sin separadores (ej: `D48C49005301`).
* **QoS por defecto:** `1` (At least once).
* **Keepalive:** `30` segundos (vía Wi-Fi) / `60` segundos (vía Móvil/4G).
* **Clean Session:** `true`.

---

## 2. Mapa de Tópicos

El prefijo estándar es `m/wifi/{UID}/`:

| Tópico | Dirección | Descripción | Payload |
|---|---|---|---|
| `m/wifi/{UID}/inst` | Dispositivo ➔ Servidor | Mediciones instantáneas (V, I, P, Q, S, FP) | JSON Fase R, S, T y Total |
| `m/wifi/{UID}/acc` | Dispositivo ➔ Servidor | Energía activa y reactiva acumulada | JSON con kWh y kVARh |
| `m/wifi/{UID}/energyio` | Dispositivo ➔ Servidor | Energía neta, importada y exportada | JSON bidireccional |
| `m/wifi/{UID}/harmonics` | Dispositivo ➔ Servidor | THD por fase, si está habilitado en el equipo | JSON por número de fase (0→R, 1→S, 2→T) |
| `m/wifi/{UID}/status` | Dispositivo ➔ Servidor | Calidad Wi-Fi, RSSI, IP y uptime | JSON de estado |
| `m/wifi/{UID}/event` | Dispositivo ➔ Servidor | Alarmas de límites superados | JSON de evento |
| `m/wifi/{UID}/add` | Dispositivo ➔ Servidor | Auto-registro en primer encendido | JSON con info del equipo |
| `m/wifi/{UID}/onoff` | Dispositivo ➔ Servidor | Notificación de encendido / apagado | JSON de estado de relé/energía |
| `m/wifi/{UID}/conf/com` | Servidor ➔ Dispositivo | Comandos de configuración remota | JSON de comando |
| `m/wifi/{UID}/conf/rta` | Dispositivo ➔ Servidor | Respuesta a comandos del servidor | JSON de resultado |

---

## 3. Esquemas de Payload JSON

### A. Telemetría Instantánea (`m/wifi/{UID}/inst`)

> [!NOTE]
> **Cadencia de Publicación:**  
> • **Modo Estándar de Fábrica (Firmware SmartPlus / HOME V2.0):** Publicación periódica **cada 5 minutos (300 segundos)** sincronizada al segundo `:00`/`:01` de cada ventana temporal.  
> • **Modo Alta Frecuencia / Ráfaga:** Soporte backend para publicaciones sub-minutales (cada 1 a 5 segundos) en tiempo real.

El backend procesa de forma transparente dos estructuras de payload:

#### 1. Formato Compacto Nativo (Firmware Oficial):
```json
{
  "t": 1787447872,
  "a": 0,
  "f": [
    {"n": "R", "v": 228.7, "i": 12.4, "p": 2835.8, "q": 320.1},
    {"n": "S", "v": 228.3, "i": 10.1, "p": 2305.8, "q": 210.0},
    {"n": "T", "v": 229.1, "i": 8.5, "p": 1947.3, "q": 180.5}
  ]
}
```

#### 2. Formato Extendido / Normalizado:
```json
{
  "timestamp": 1723652400,
  "phase_r": {
    "voltage_V": 228.7,
    "current_A": 12.4,
    "net_active_power_W": 2835.8,
    "net_reactive_power_VAR": 320.1,
    "net_apparent_power_VA": 2853.8,
    "power_factor": 0.99
  },
  "phase_s": {
    "voltage_V": 228.3,
    "current_A": 10.1,
    "net_active_power_W": 2305.8,
    "net_reactive_power_VAR": 210.0,
    "net_apparent_power_VA": 2315.3,
    "power_factor": 0.99
  },
  "phase_t": {
    "voltage_V": 229.1,
    "current_A": 8.5,
    "net_active_power_W": 1947.3,
    "net_reactive_power_VAR": 180.5,
    "net_apparent_power_VA": 1955.6,
    "power_factor": 0.99
  },
  "total": {
    "net_active_power_W": 7088.9,
    "net_reactive_power_VAR": 710.6,
    "net_apparent_power_VA": 7124.7,
    "power_factor": 0.99
  }
}
```


### B. Energía Acumulada (`m/wifi/{UID}/acc` / `energyio`)

```json
{
  "timestamp": 1723652400,
  "total": {
    "net_active_energy_KWH": 12450.85,
    "net_reactive_energy_KVARH": 3120.40,
    "imported_active_energy_KWH": 12450.85,
    "exported_active_energy_KWH": 0.00,
    "imported_reactive_energy_KVARH": 3120.40,
    "exported_reactive_energy_KVARH": 0.00
  }
}
```

### C. Estado y Diagnóstico (`m/wifi/{UID}/status`)

```json
{
  "wifi_sta": {
    "enabled": true,
    "connected": true,
    "quality": 85,
    "dbm": -58,
    "ssid": "Planta_Industrial_1",
    "ip": "192.168.1.150",
    "mac": "D4:8C:49:00:53:01"
  },
  "device_info": {
    "serial_number": "377",
    "device_name": "Tablero Principal Molino",
    "device_model": "SmartPlus",
    "device_fw": "V1.3.0",
    "hw_model": "HOME V2.0",
    "uptime": 128540
  }
}
```

---

## 4. Perfiles de Configuración del Broker

El equipo dispone de dos perfiles según el entorno:

1. **Perfil Oficial Powermeter:** Apunta a `mqtt.powermeter.com.ar:8884` con TLS y certificado CA oficial.
2. **Perfil Datamaq Telemetry:** Apunta a tu servidor VPS (puerto `8883`, TLS y usuario). Ver [`provisioning_guide.md`](provisioning_guide.md).

---

## 5. Política de Ingesta, Downsampling y Persistencia

Para optimizar el uso de la base de datos MySQL manteniendo alta fidelidad visual en los tableros de control:

1. **Live Stream WebSocket (Tiempo Real):**
   * Cada mensaje se retransmite a los clientes de `/ws/live` que pueden ver esa planta. Ver [`tiempo-real.md`](tiempo-real.md).

2. **Downsampling a 5 Minutos (Base de Datos):**
   * Las mediciones instantáneas (`/inst`) se persisten en la tabla `telemetry_instantaneous` cada 300 segundos por dispositivo.
   * Si se detectan anomalías de calidad de energía (ej: tensión fuera de rango $\pm 10\%$), las alertas se persisten de inmediato independientemente del downsampling.

3. **Throttling de Latidos (60s):**
   * La fecha `last_seen_at` y el estado `ONLINE` del medidor en la tabla `devices` se actualizan en la base de datos a lo sumo 1 vez por minuto.
   * Un equipo desactivado (`is_active = 0`) nunca figura `ONLINE`, aunque publique; el monitor de salud pasa a `OFFLINE` el que haya quedado así, sin abrir alerta (#552).

4. **Acumulados de Energía (`/acc` / `/energyio`):**
   * Se registran en la tabla `telemetry_energy` con valores acumulados monótonos crecientes de kWh y kVARh para cálculos de consumo y facturación.

---

## 6. Protocolo MQTT de Autómatas (Powermeter Automate 24V-4M)

El **Powermeter Automate 24V-4M** (PLC industrial con procesador dual-core ESP32, 12 E/S digitales y 12 analógicas) utiliza una jerarquía de tópicos propia bajo el prefijo `auto24v4m/{id}/`:

### A. Mapa de Tópicos del Automate

| Tópico | Dirección | Descripción | Payload |
|---|---|---|---|
| `auto24v4m/{id}/status/v1` | Automate ➔ Servidor | Estado de conectividad, IP, RSSI, uptime y memoria | JSON de status |
| `auto24v4m/{id}/onoff/v1` | Automate ➔ Servidor | Notificación LWT (Online / Offline) | JSON con timestamp |
| `auto24v4m/{id}/inst/io/v1` | Automate ➔ Servidor | Lectura instantánea de E/S digitales (P1-P12) y analógicas (A1-A2) | JSON estructurado por puerto |
| `auto24v4m/{id}/inst/block/v1` | Automate ➔ Servidor | Lectura instantánea de bloques de función lógica | JSON de bloques de control |
| `auto24v4m/{id}/rt/io/v1` | Automate ➔ Servidor | Ráfaga / Tiempo real de E/S discretas y analógicas | JSON de ráfaga (1-5s) |
| `auto24v4m/{id}/conf/com` | Servidor ➔ Automate | Comandos de configuración remota (salidas, setpoints) | JSON de comando |
| `auto24v4m/{id}/conf/rta` | Automate ➔ Servidor | Respuesta a comandos de configuración | JSON de confirmación |
| `auto24v4m/{id}/ka` | Automate ➔ Servidor | Latido periódico (Keep-Alive) | JSON compacto |
| `auto24v4m/{id}/datalogger/v1` | Automate ➔ Servidor | Descarga de buffer histórico local de la MicroSD | JSON de buffer |

> **fw V1.4.1 difiere de esta tabla** (#540): publica además `auto24v4m/{id}/data/up/v1` (lista de
> `{id, t, v}`, con `id` de variable del diagrama) y manda `inst/io` como `{used, free}` (`rt/io`, según #540). Qué procesa
> el servidor y qué falta confirmar: [`integracion-automate-plc.md`](integracion-automate-plc.md), sección 5.

### B. Esquema de Payload `inst/io/v1` (Entradas / Salidas)

```json
{
  "id": 1,
  "t": "2026-09-11 11:00:00",
  "v": 1
}
```
* `id`: Identificador numérico del puerto (1-12 para digitales P1..P12, 13-14 para analógicos A1..A2).
* `t`: Timestamp en formato ISO/string.
* `v`: Valor leído (0 o 1 en digitales; flotante 0-10V / 4-20mA en analógicos).

---

## 7. Powermeter Pro15 (varios medidores en un equipo)

Publica en `pro15/{MAC}/{sub}/v1`, con `sub` en `inst`, `acc`, `energyio`, `thd`, `onoff` y `status`
(`src/domain/telemetria/servicios/pro15_payload.py`).

- Cada mensaje trae una lista con un bloque por medidor interno. Las fases van **por posición** (0→R, 1→S, 2→T).
- Cada medidor es un dispositivo propio: la identidad es `(device_uid, medidor_id)`. Las rutas que reciben solo la MAC
  resuelven el medidor 0; los demás se piden por su `id` interno o como `MAC#n`.
- **No está en la suscripción por defecto** (`MQTT_TOPIC_PREFIX` vale `m/wifi/#,auto24v4m/#`). Para usarlo hay que agregar
  `pro15/#` y dar permiso de lectura en el broker.

## 8. Cómo se protege la ingesta

- Sesión persistente (`MQTT_CLEAN_SESSION=false`) y reconexión con espera de 1 a 60 s.
- Un mensaje idéntico dentro de 120 s se descarta (`MQTT_DEDUP_VENTANA_SEGUNDOS`): QoS 1 puede entregarlo dos veces.
- La base se escribe fuera del hilo de red (`MQTT_WORKER_MAX_THREADS`, 2). Se descarta todo mensaje de más de 64 KiB o
  que no sea un objeto JSON.
- `MQTT_TOPIC_PREFIX` sin comodín se rechaza al arrancar.
