# Guía de Configuración y Puesta en Marcha: Automate 24V-4M en planta

Esta guía describe cómo se conecta un Automate 24V-4M al backend de Datamaq y qué hace la ingesta con sus
mensajes. Para quién hace qué y en qué orden, ver el runbook de la puesta en marcha en Madygraf:
[`docs/runbook-automate-madygraf.md`](runbook-automate-madygraf.md).

Corregida el 2026-11-23 (issue #291). Versión anterior: afirmaba parseo de `status/v1` y `onoff/v1`, usaba el
puerto 8884, y apuntaba a una ruta local que no existe. Ninguno de esos puntos era correcto.

---

## 1. Activo y cableado de referencia

- **Activo monitoreado:** máquina confeccionadora de bolsas (en Madygraf).
- **Entrada digital P1:** contador de producción. Cada pulso (corte o soldadura) es un flanco de subida.
- **Entradas P2 a P12:** libres. Los contactores de motores se conectan aquí cuando se instalen (issue #289).
- **Medidor de potencia:** Smart Plus, dedicado a la máquina.

## 2. Qué hace la ingesta con los mensajes del Automate

Los tópicos y campos son los documentados en `docs/powermeter_mqtt_protocol.md` (§6). La ingesta
(`src/application/use_cases/ingesta/ingestar_automate.py`) procesa:

| Tópico | Qué hace |
|---|---|
| `auto24v4m/{id}/inst/io/v1` | Lectura periódica de E/S. Cada cambio de nivel en un canal es un flanco. |
| `auto24v4m/{id}/rt/io/v1` | Ráfaga (1 a 5 s). Mismo tratamiento que `inst/io`. |
| `auto24v4m/{id}/datalogger/v1` | Buffer local del equipo, reenviado tras un corte. Se ordena por tiempo antes de aplicarlo. |
| `auto24v4m/{id}/onoff/v1` | Se registra en el log (`automate_onoff`). No se guarda como estado: el protocolo no documenta sus campos. |
| `auto24v4m/{id}/status/v1` | Solo actualiza el heartbeat del dispositivo. **No se parsea su contenido**: el protocolo no documenta campos que persistir. |

### Qué se guarda

- **Contador de producción (P1 sin contactor):** cada flanco de subida suma una unidad. Se guarda en la tabla
  `produccion_automate` con el total acumulado. El total sobrevive a los reinicios del proceso.
- **Canales con contactor (issue #289):** se guarda la línea base y cada cambio de estado en
  `estados_entrada_automate`. No alimentan la potencia simulada.
- **Mensajes periódicos con nivel alto sostenido:** no suman impulsos. Solo cuenta el flanco.

### Hora del equipo

- Se usa la marca `t` del equipo, no la hora de llegada al servidor.
- `t` con zona (`2026-11-22T10:00:00Z` o con offset) o epoch: hora confiable.
- `t` sin zona (`2026-11-22 10:00:00`, como en el ejemplo del protocolo): se interpreta en la zona configurada en
  `AUTOMATE_TZ` (IANA, por defecto `UTC`) y se guarda con `hora_confiable = false`.
- Si el desvío contra el reloj del servidor supera `AUTOMATE_DESVIO_MAX_S` (5 s por defecto), se marca la fila
  y se registra `automate_desvio_reloj`.
- **Qué no sabemos:** si el firmware del Automate publica `t` con zona. La documentación del repo no lo dice.
  Hasta que se confirme en el equipo, `AUTOMATE_TZ` debe tener la zona real de la planta.

### Secuencia

- Si el equipo envía `seq`, la ingesta cuenta los mensajes que faltan y avisa (`automate_seq_perdidos`).
  El protocolo no documenta `seq` hoy: es un requisito para el firmware, no una garantía.

### Estado fuera de línea

- Cada mensaje (incluido `status`) actualiza el heartbeat. Si no llega tráfico durante
  `DISPOSITIVO_OFFLINE_TIMEOUT_S` (900 s por defecto), el monitor de salud marca el dispositivo como fuera de línea y
  genera la alerta de comunicación. Ver `src/application/use_cases/monitorear_salud_dispositivos.py`.

---

## 3. Configuración del equipo (en planta)

Todo equipo de Datamaq conecta al broker por TLS al puerto **8883**, con usuario y certificado. Ver
`docs/provisioning_guide.md`, que es la fuente de verdad del broker.

| Parámetro | Valor |
|---|---|
| Broker Host | `mqtt.datamaq.com.ar` |
| Puerto | **`8883`** (TLS). El 8884 no existe en el broker de Datamaq: es el de la fábrica Powermeter. |
| Seguridad | TLS con validación de servidor. CA: ISRG Root X1 (Let's Encrypt). |
| Usuario MQTT | el que asigna DevOps para este equipo (ver el runbook). No se escribe aquí. |
| Contraseña | la entrega DevOps al dueño. No se escribe en documentos. |
| Topic base | `auto24v4m/{id}/` (el `id` es la MAC del equipo, sin separadores, en mayúsculas) |

**Qué no está documentado en el repo:** si el firmware del Automate 24V-4M soporta TLS en `8883` y con qué
certificado. Los medidores Smart Plus sí lo usan (`provisioning_guide.md`). Antes de la instalación, el dueño debe
confirmarlo en la interfaz del equipo o con el proveedor. Si no lo soporta, la conexión requiere otra solución
que hoy no está en el repo.

La interfaz web local del equipo (`http://192.168.4.1` según la guía anterior) tampoco está documentada en el repo.
Verificar en el equipo antes de dar instrucciones al dueño.

---

## 4. Alta en el backend (VPS)

```bash
cd /ruta/al/proyecto/datamaq-telemetry
.venv/bin/python scripts/provision_confeccionadora.py \
  --smartplus-mac <MAC_SMARTPLUS> \
  --automate-id <ID_AUTOMATE> \
  --org "Cliente Confecciones" \
  --planta "Planta Principal" \
  --maquina "Confeccionadora de Bolsas" \
  --dry-run
```

Primero con `--dry-run`. Sin esa bandera, el script escribe en la base de producción: solo con confirmación del dueño.

El script crea los dispositivos Smart Plus y Automate asociados a la planta, y la máquina. **No vincula el contador
de P1 a la máquina:** la producción se cuenta desde el dispositivo Automate.

La organización y la planta deben existir en `data/organizaciones.yml`. El script no las crea.

---

## 5. Verificación

Ver el runbook de Madygraf, §5. La verificación es de solo lectura.

---

## 6. Próximos pasos

- **Calibración del umbral de marcha:** el umbral de cadencia (`umbral_marcha_ppm`, 30 por defecto) se ajusta con la
  velocidad real de la máquina. Hoy es un valor de arranque.
- **Tercer medidor (acometida general):** pendiente de acceso a sus datos.
